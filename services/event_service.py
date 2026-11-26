import asyncio
from typing import Any

import discord
from dateutil import parser, tz
from discord import app_commands

import database
from database import DEFAULT_TIMEZONE
from services.discord_resource_service import (
    delete_event_temp_role,
    resolve_discord_channel,
)
from utils.i18n import t
from utils.logger import log


async def resolve_target_events(
    event_id: str,
    guild_id: int | None = None,
    occurrence: int | None = None,
) -> tuple[dict[str, Any] | None, list[dict[str, Any]], list[str] | None]:
    """
    Resolves event records from an event_id or series:config_name specifier.
    Returns: (primary_event_dict, all_matched_events_list, bulk_ids_list_if_series_root)
    """
    matched_events: list[dict[str, Any]] = []
    primary_event: dict[str, Any] | None = None
    bulk_ids: list[str] | None = None

    if event_id.startswith("series:"):
        config_name = event_id.replace("series:", "")
        series_events = await database.get_active_events_by_config(config_name, guild_id)
        if series_events:
            matched_events = [dict(ev) for ev in series_events]
            if occurrence is not None and 1 <= occurrence <= len(matched_events):
                primary_event = matched_events[occurrence - 1]
            elif matched_events:
                primary_event = matched_events[0]
                bulk_ids = [ev["event_id"] for ev in matched_events]
    else:
        db_event = await database.get_active_event(event_id, guild_id)
        if not db_event:
            db_event = await database.get_active_event(event_id)
        if db_event:
            primary_event = dict(db_event)
            matched_events = [primary_event]

    return primary_event, matched_events, bulk_ids

async def search_events_autocomplete(
    guild_id: int | None,
    current: str,
) -> list[app_commands.Choice[str]]:
    """
    Unified autocomplete search for active events and series for a guild.
    """
    active_events = await database.get_active_events(guild_id)
    series: dict[str, list[dict[str, Any]]] = {}
    single_events: list[dict[str, Any]] = []

    for ev in active_events:
        cfg = ev.get("config_name")
        if cfg and cfg != "manual":
            if cfg not in series:
                series[cfg] = []
            series[cfg].append(ev)
        else:
            single_events.append(ev)

    results: list[app_commands.Choice[str]] = []
    q = (current or "").lower()

    # 1. Match series
    for config_name, evs in series.items():
        title = evs[0].get("title", config_name)
        if q and q not in title.lower() and q not in config_name.lower():
            continue
        label = t("LBL_SERIES_AUTOCOMPLETE", guild_id=guild_id, title=title, count=len(evs))
        results.append(app_commands.Choice(name=label[:100], value=f"series:{config_name}"))

    # 2. Match single events
    for ev in single_events:
        title = ev.get("title") or t("LBL_UNNAMED_EVENT", guild_id=guild_id)
        eid = ev["event_id"]
        if q and q not in title.lower() and q not in eid.lower():
            continue
        label = t("LBL_EVENT_AUTOCOMPLETE", guild_id=guild_id, title=title, id=eid)
        results.append(app_commands.Choice(name=label[:100], value=eid))

    return results[:25]

async def remove_events_with_cleanup(
    bot: discord.Client,
    events: list[dict[str, Any]],
    guild: discord.Guild | None = None,
    actor: discord.User | discord.Member | str | None = None,
    update_cards: bool = True,
) -> list[str]:
    """
    Deactivates card buttons in Discord channels, deletes temporary roles,
    and removes event records from the database.
    Returns list of removed event IDs.
    """
    sem = asyncio.Semaphore(4)

    async def _cleanup_one(ev: dict[str, Any]) -> str:
        eid = ev["event_id"]
        guild_id = ev.get("guild_id")
        resolved_guild = guild or (bot.get_guild(int(guild_id)) if guild_id else None)

        async with sem:
            # 1. Update Discord card to deleted state and disable buttons
            msg_id = ev.get("message_id")
            chan_id = ev.get("channel_id")
            if update_cards and msg_id and chan_id:
                try:
                    channel = await resolve_discord_channel(bot, chan_id)
                    fetch_fn = getattr(channel, "fetch_message", None)
                    if callable(fetch_fn):
                        msg = await fetch_fn(int(msg_id))
                        if msg:
                            try:
                                view = discord.ui.View.from_message(msg)
                                for child in view.children:
                                    if hasattr(child, "disabled"):
                                        child_item: Any = child
                                        child_item.disabled = True
                                await msg.edit(view=view)
                            except Exception:
                                await msg.edit(view=None)
                except Exception as e:
                    log.warning("[EventService] Could not update card for %s: %s", eid, e)

            # 2. Temp role deletion
            temp_role_id = ev.get("temp_role_id")
            if temp_role_id and resolved_guild:
                reason = f"Event {eid} removed by {actor}" if actor else f"Event {eid} removed"
                await delete_event_temp_role(resolved_guild, temp_role_id, eid, reason=reason)

            # 3. Database deletion
            if guild_id is not None:
                await database.delete_active_event(eid, guild_id)
            else:
                await database.delete_active_event(eid)
            return eid

    return list(await asyncio.gather(*(_cleanup_one(ev) for ev in events)))

async def update_event_time_parsed(event_id: str, new_time_str: str) -> float:
    """Parses a time string using the bot's default timezone and updates the database."""
    local_tz = tz.gettz(DEFAULT_TIMEZONE)
    dt = parser.parse(new_time_str).replace(tzinfo=local_tz)
    timestamp = dt.timestamp()
    await database.update_event_time(event_id, timestamp)
    return timestamp
