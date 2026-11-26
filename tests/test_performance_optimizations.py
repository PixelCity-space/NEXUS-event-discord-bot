"""Tests verifying performance optimizations (caching, batching, reduced DB queries, parallel lookups)."""

from pathlib import Path
from unittest.mock import AsyncMock, MagicMock, patch

import discord
import pytest

from cogs.event_commands.views.audit import ReliabilityAuditView
from cogs.event_ui.rsvp_manager import handle_rsvp
from cogs.scheduler_task.jobs.reminders import handle_reminders
from database.repositories import reminders as reminder_repo
from database.repositories import rsvps as rsvp_repo
from database.repositories import settings as settings_repo
from main import EventBot
from utils import templates
from utils.auth import is_admin
from utils.cache import guild_cache, stats_cache


def test_template_data_is_cached_and_isolated():
    """Repeated get_template_data calls reuse parsed output while isolating caller mutations."""
    templates._TEMPLATE_DATA_CACHE.clear()
    with patch("utils.templates.parse_emoji_config", wraps=templates.parse_emoji_config) as spy_parse:
        first = templates.get_template_data("mmo")
        second = templates.get_template_data("mmo")

        assert first is not None and second is not None
        assert spy_parse.call_count == 1

        first["options"][0]["label"] = "Mutated"
        third = templates.get_template_data("mmo")
        assert third is not None
        assert third["options"][0]["label"] != "Mutated"


@pytest.mark.asyncio
async def test_get_global_stats_uses_stats_cache():
    """get_global_stats caches results in stats_cache and avoids repeated COUNT queries."""
    stats_cache.clear_sync()
    mock_pool = MagicMock()
    mock_pool.fetchval = AsyncMock(side_effect=[3, 12, 40])

    with patch("database.repositories.settings.get_pool", return_value=mock_pool):
        res1 = await settings_repo.get_global_stats()
        res2 = await settings_repo.get_global_stats()

        assert res1 == {"guilds": 3, "events": 12, "rsvps": 40}
        assert res2 == res1
        assert mock_pool.fetchval.call_count == 3


@pytest.mark.asyncio
async def test_is_admin_reuses_warm_guild_cache():
    """is_admin reads settings from warm guild_cache without hitting database.get_all_guild_settings."""
    guild_cache.set_sync("777", {"overrides": {}, "settings": {"admin_role_ids": "99"}, "lang": "en"})

    interaction = MagicMock(spec=discord.Interaction)
    interaction.guild_id = 777
    interaction.channel_id = 111
    interaction.client = MagicMock()
    interaction.client.is_owner = AsyncMock(return_value=False)
    role = MagicMock()
    role.id = 99
    interaction.user = MagicMock(spec=discord.Member)
    interaction.user.guild_permissions = MagicMock(administrator=False)
    interaction.user.roles = [role]

    with patch("database.get_all_guild_settings", new_callable=AsyncMock) as mock_db:
        assert await is_admin(interaction) is True
        mock_db.assert_not_called()


@pytest.mark.asyncio
async def test_get_rsvps_batch_and_startup_preloading():
    """get_rsvps_batch groups RSVPs in one query and startup passes preloaded data into prepare."""
    mock_pool = MagicMock()
    mock_pool.fetch = AsyncMock(
        return_value=[
            {"event_id": "E1", "user_id": 10, "status": "accepted"},
            {"event_id": "E1", "user_id": 11, "status": "declined"},
            {"event_id": "E2", "user_id": 12, "status": "accepted"},
        ]
    )
    with patch("database.repositories.rsvps.get_pool", return_value=mock_pool):
        grouped = await rsvp_repo.get_rsvps_batch(["E1", "E2", "E3"])
        assert len(grouped["E1"]) == 2
        assert len(grouped["E2"]) == 1
        assert "E3" not in grouped
        assert await rsvp_repo.get_rsvps_batch([]) == {}

    with patch("main.config._data", {"command_prefix": "!", "master_guild_ids": []}):
        bot = EventBot()
    bot.add_view = MagicMock()
    active_events = [{"event_id": "E1", "config_name": "manual", "guild_id": "1"}]

    with (
        patch("main.load_custom_sets", new_callable=AsyncMock),
        patch("database.get_active_events", new_callable=AsyncMock, return_value=active_events),
        patch("database.get_rsvps_batch", new_callable=AsyncMock, return_value={"E1": [{"user_id": 10, "status": "accepted"}]}),
        patch("database.get_active_event", new_callable=AsyncMock) as mock_get_ev,
        patch("database.get_rsvps", new_callable=AsyncMock) as mock_get_rsvp,
    ):
        await bot._load_persistent_views()
        bot.add_view.assert_called_once()
        mock_get_ev.assert_not_called()
        mock_get_rsvp.assert_not_called()


@pytest.mark.asyncio
async def test_handle_rsvp_passes_updated_state_without_extra_fetches():
    """handle_rsvp reuses db_event and atomic result RSVPs instead of re-querying during refresh."""
    view = MagicMock()
    view.event_id = "EVT-FAST"
    view.bot = MagicMock()
    view.event_conf = {"title": "Fast", "status": "active", "max_accepted": 5, "use_waiting_list": True}
    view.active_set = {"options": [{"id": "accepted", "label": "Go", "positive": True}], "positive": ["accepted"]}
    new_view = MagicMock()
    new_view.prepare = AsyncMock()
    view.__class__ = MagicMock(return_value=new_view)

    inter = MagicMock(spec=discord.Interaction)
    inter.guild_id = 123
    inter.channel_id = 456
    inter.user = MagicMock(spec=discord.Member)
    inter.user.id = 42
    inter.user.roles = []
    inter.guild = None
    inter.response = MagicMock(defer=AsyncMock(), is_done=MagicMock(return_value=True))
    inter.edit_original_response = AsyncMock()

    db_event = {"event_id": "EVT-FAST", "status": "active", "guild_id": "123", "config_name": "manual"}
    rsvps_after = [{"user_id": 42, "status": "accepted"}]

    with (
        patch("database.get_active_event", new_callable=AsyncMock, return_value=db_event) as mock_get_ev,
        patch(
            "database.join_or_update_rsvp_atomic",
            new_callable=AsyncMock,
            return_value={
                "target_status": "accepted",
                "old_status": None,
                "is_full": False,
                "is_waitlist": False,
                "rsvps": rsvps_after,
            },
        ),
        patch("database.get_rsvps", new_callable=AsyncMock) as mock_get_rsvps,
    ):
        await handle_rsvp(view, inter, "accepted")
        assert mock_get_ev.call_count == 1
        mock_get_rsvps.assert_not_called()
        new_view.prepare.assert_called_once_with(db_event=db_event, rsvps=rsvps_after)


@pytest.mark.asyncio
async def test_audit_view_resolves_members_in_batch():
    """ReliabilityAuditView.build resolves uncached members via batched helper."""
    bot = MagicMock()
    guild = MagicMock(spec=discord.Guild)
    guild.id = 555
    guild.get_member.return_value = None
    m1 = MagicMock(display_name="Alice")
    m2 = MagicMock(display_name="Bob")
    guild.fetch_member = AsyncMock(side_effect=[m1, m2])

    stats = [
        {"user_id": 101, "noshow_count": 1, "total_past_rsvps": 4},
        {"user_id": 102, "noshow_count": 2, "total_past_rsvps": 5},
    ]
    view = ReliabilityAuditView(bot, guild, stats)
    await view.build()
    assert view.name_cache == {"101": "Alice", "102": "Bob"}


@pytest.mark.asyncio
async def test_multi_slot_reminders_use_batch_mark_sent():
    """handle_reminders marks multiple due slots in a single batch DB call."""
    now = 1780000000.0
    db_event = {
        "event_id": "EVT-MULTI",
        "guild_id": "111",
        "channel_id": 222,
        "title": "Raid",
        "start_time": now + 600,
        "reminder_type": "ping",
        "icon_set": "standard",
    }
    reminders = [
        {"slot_idx": 0, "offset_str": "1h", "method": "ping", "target": "coming", "sent": 0, "custom_message": None},
        {"slot_idx": 1, "offset_str": "15m", "method": "ping", "target": "coming", "sent": 0, "custom_message": None},
    ]
    bot = MagicMock()

    with (
        patch("database.get_rsvps", new_callable=AsyncMock, return_value=[{"user_id": 1, "status": "i_m_coming"}]),
        patch("cogs.scheduler_task.jobs.reminders.send_event_alert", new_callable=AsyncMock),
        patch("database.mark_reminder_slots_sent", new_callable=AsyncMock) as mock_batch_sent,
    ):
        await handle_reminders(bot, db_event, now, preloaded_reminders=reminders)
        mock_batch_sent.assert_called_once_with("EVT-MULTI", [0, 1])

    mock_pool = MagicMock()
    mock_pool.execute = AsyncMock()
    mock_pool.fetchval = AsyncMock(return_value=0)
    with patch("database.repositories.reminders.get_pool", return_value=mock_pool):
        await reminder_repo.mark_reminder_slots_sent("EVT-MULTI", [0, 1])
        assert mock_pool.execute.call_count == 2


def test_performance_indexes_migration_exists():
    """Verifies migration 003 defines the expected performance indexes."""
    sql_path = Path("database/migrations/003_performance_indexes.sql")
    assert sql_path.exists()
    sql = sql_path.read_text(encoding="utf-8")
    assert "idx_active_events_active_status" in sql
    assert "idx_active_events_guild_config" in sql
    assert "idx_rsvps_event_joined_at" in sql
    assert "idx_rsvps_noshow_user" in sql
