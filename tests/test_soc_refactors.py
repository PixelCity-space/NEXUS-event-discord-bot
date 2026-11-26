from unittest.mock import AsyncMock, MagicMock, patch

import discord
import pytest

from cogs.event_ui.actions.card_actions import determine_wizard_type
from cogs.event_ui.actions.postpone_actions import parse_reschedule_times
from services.discord_resource_service import (
    build_ping_prefix,
    create_event_discussion_thread,
    delete_event_temp_role,
    disable_view_buttons,
)
from services.rsvp_service import (
    _rsvp_cooldowns,
    execute_rsvp_change,
    execute_waitlist_promotion,
    merge_role_limits,
    resolve_positive_statuses,
    validate_rsvp_eligibility,
)
from utils.enums import EventStatus
from utils.normalizers import (
    normalize_image_urls_for_store,
    normalize_rsvp_allowed_role_ids_value,
)
from utils.ui_helpers import make_button, make_select_option


@pytest.fixture(autouse=True)
def reset_rsvp_cooldowns():
    _rsvp_cooldowns.clear()
    yield
    _rsvp_cooldowns.clear()


def test_rsvp_service_pure_eligibility_and_limits():
    now = 1780000000.0
    db_event = {
        "event_id": "EVT-PURE-1",
        "guild_id": "10",
        "status": EventStatus.ACTIVE,
        "use_waiting_list": True,
        "rsvp_allowed_role_ids": "111,222",
    }

    # Not a guild member
    err_member = validate_rsvp_eligibility(db_event, 1, 10, False, set(), now=now)
    assert err_member is not None and err_member[0] == "ERR_RSVP_NEED_SERVER"

    # Cooldown was triggered on first eligible call; clear and test role missing
    _rsvp_cooldowns.clear()
    err_role = validate_rsvp_eligibility(db_event, 1, 10, True, {"999"}, now=now)
    assert err_role is not None and err_role[0] == "ERR_RSVP_ROLE_REQUIRED"

    # Second call immediately hits cooldown
    err = validate_rsvp_eligibility(db_event, 1, 10, True, {"111"}, now=now + 5)
    assert err is not None and err[0] == "ERR_RSVP_COOLDOWN"

    # After cooldown expires with matching role -> eligible
    assert validate_rsvp_eligibility(db_event, 1, 10, True, {"111"}, now=now + 61) is None

    active_set = {
        "options": [
            {"id": "tank", "positive": True, "max_slots": 2},
            {"id": "dps", "positive": True},
            {"id": "declined", "positive": False},
        ]
    }
    assert resolve_positive_statuses(active_set) == ["tank", "dps"]
    assert merge_role_limits(active_set, {"dps": 5}) == {"dps": 5, "tank": 2}


@pytest.mark.asyncio
async def test_rsvp_service_execute_change_and_promotion():
    active_set = {
        "options": [
            {"id": "accepted", "label": "Going", "positive": True, "max_slots": 2},
            {"id": "declined", "label": "No", "positive": False},
        ],
        "positive": ["accepted"],
    }
    db_event = {"event_id": "EVT-1", "extra_data": "{}"}
    event_conf = {"max_accepted": 2, "use_waiting_list": True}

    with patch("database.join_or_update_rsvp_atomic", new_callable=AsyncMock) as mock_join:
        mock_join.return_value = {
            "target_status": "declined",
            "old_status": "accepted",
            "is_full": False,
            "is_waitlist": False,
            "error": None,
        }
        res = await execute_rsvp_change("EVT-1", 42, "declined", db_event, event_conf, active_set, guild_id=10)
        assert res.allowed is True
        assert res.should_promote is True
        assert res.is_positive_now is False

    with patch("database.promote_waiting_users_atomic", new_callable=AsyncMock) as mock_prom:
        mock_prom.return_value = [{"user_id": 77, "target_role": "accepted"}]
        promoted = await execute_waitlist_promotion("EVT-1", event_conf, active_set, {})
        assert promoted == [(77, "accepted")]


def test_parse_reschedule_times_and_determine_wizard_type():
    ts_s, ts_e, err = parse_reschedule_times("2026-12-01 18:00", "2026-12-01 20:00", "UTC")
    assert err is None and ts_s is not None and ts_e is not None and ts_e > ts_s

    _, _, err_bad_start = parse_reschedule_times("not-a-date", "", "UTC")
    assert err_bad_start == "ERR_INVALID_START"

    _, _, err_bad_end = parse_reschedule_times("2026-12-01 18:00", "not-a-date", "UTC")
    assert err_bad_end == "ERR_INVALID_END"

    assert determine_wizard_type({"lobby_mode": True}) == "lobby"
    assert determine_wizard_type({"config_name": "manual"}) == "single"
    assert determine_wizard_type({"config_name": "weekly_raid"}) == "series"


@pytest.mark.asyncio
async def test_discord_resource_helpers():
    assert build_ping_prefix(0) == ""
    assert build_ping_prefix("12345") != ""

    # Thread helper persists thread_id
    mock_msg = MagicMock()
    mock_thread = MagicMock()
    mock_thread.id = 999888
    mock_msg.create_thread = AsyncMock(return_value=mock_thread)
    event_data = {"title": "Raid", "extra_data": "{}"}

    with patch("database.update_active_event", new_callable=AsyncMock) as mock_up:
        tid = await create_event_discussion_thread(mock_msg, "EVT-1", event_data, start_time=1780000000.0)
        assert tid == 999888
        mock_up.assert_called_once()
        assert '"thread_id": 999888' in event_data["extra_data"]

    # Role delete returns False when missing manage_roles
    guild = MagicMock(spec=discord.Guild)
    guild.id = 1
    guild.me = MagicMock()
    guild.me.guild_permissions.manage_roles = False
    assert await delete_event_temp_role(guild, 555, "EVT-1") is False

    # disable_view_buttons traverses Container -> ActionRow -> Button keeping prefixes
    btn1 = discord.ui.Button(label="Join", custom_id="accepted_EVT-1")
    btn2 = discord.ui.Button(label="Reschedule", custom_id="resched_EVT-1")
    row = discord.ui.ActionRow(btn1, btn2)
    container = discord.ui.Container(row)
    view = discord.ui.LayoutView(timeout=None)
    view.add_item(container)

    disable_view_buttons(view, keep_prefixes=("resched_",))
    assert btn1.disabled is True
    assert btn2.disabled is False


def test_normalizers_and_ui_helpers():
    assert normalize_rsvp_allowed_role_ids_value("<@&111>, 222, 111") == "111,222"
    assert normalize_image_urls_for_store([" https://a.png ", ""]) == "https://a.png"

    opt = make_select_option("🛡️ Tank")
    assert opt.label == "Tank"
    assert opt.emoji.name == "🛡️"

    btn = make_button("⚔️ DPS")
    assert btn.label == "DPS"
    assert btn.emoji.name == "⚔️"
