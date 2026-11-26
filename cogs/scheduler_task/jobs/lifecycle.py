from typing import Any

import discord

import database
from cogs.event_ui import DynamicEventView
from services.discord_resource_service import resolve_discord_channel
from services.recurrence_service import is_lobby_expired, should_auto_archive_event
from utils.cache import archive_hours_cache
from utils.enums import EventStatus
from utils.logger import log


async def get_cached_auto_archive_hours(guild_id: str | None) -> float:
    """Retrieves cached auto-archive hours for a guild with a 5-minute TTL."""
    if not guild_id:
        return 12.0
    gid_str = str(guild_id)
    cached = archive_hours_cache.get_sync(gid_str)
    if cached is not None:
        return cached

    archive_hours_str = await database.get_guild_setting(guild_id, "auto_archive_hours", default="12")
    try:
        val = float(archive_hours_str) if archive_hours_str else 12.0
    except Exception:
        val = 12.0

    archive_hours_cache.set_sync(gid_str, val, ttl=300.0)
    return val

async def refresh_event_card(bot: discord.Client, db_event: dict[str, Any]) -> None:
    """Refreshes the Discord UI message card for an event."""
    eid = db_event["event_id"]
    mid = db_event.get("message_id")
    cid = db_event.get("channel_id")
    if not mid or not cid:
        return
    channel = await resolve_discord_channel(bot, cid)
    if not channel:
        return
    try:
        msg = await channel.fetch_message(int(mid))
        view = DynamicEventView(bot, eid, None)
        await view.prepare(db_event=db_event)
        await msg.edit(view=view)
    except Exception as e:
        log.error(
            "[Scheduler] Could not refresh event card %s: %s", eid, e,
            guild_id=db_event.get("guild_id"),
        )

async def handle_event_completion(bot: discord.Client, db_event: dict[str, Any], now: float) -> None:
    """Marks one-time events as 'closed' after they have finished based on guild settings."""
    gid = db_event.get("guild_id")
    archive_hours = await get_cached_auto_archive_hours(gid)

    if should_auto_archive_event(db_event, now, archive_hours=archive_hours):
        await database.update_event_status(db_event["event_id"], EventStatus.CLOSED)
        log.info(
            "[Lifecycle] Auto-archived expired event %s (Threshold: %sh)",
            db_event["event_id"], archive_hours, guild_id=gid
        )
        await refresh_event_card(bot, {**db_event, "status": EventStatus.CLOSED})

async def handle_lobby_expiry(bot: discord.Client, db_event: dict[str, Any], now: float) -> None:
    """Marks fill-to-start lobbies as 'lobby_expired' if their expiration timestamp has passed."""
    if is_lobby_expired(db_event, now):
        await database.update_event_status(db_event["event_id"], EventStatus.LOBBY_EXPIRED)
        await refresh_event_card(bot, {**db_event, "status": EventStatus.LOBBY_EXPIRED})
