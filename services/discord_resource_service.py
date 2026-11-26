"""Shared Discord resource helpers (channels, temporary roles, threads, card buttons)."""

from __future__ import annotations

import datetime
from collections.abc import Iterable
from typing import Any

import discord

import database
from utils.emojis import PING
from utils.extra_data import parse_extra_data
from utils.logger import log


async def resolve_discord_channel(
    bot: discord.Client,
    channel_id: int | str | None,
) -> Any | None:
    """Resolves a Discord channel from cache, falling back to REST fetch."""
    if not channel_id:
        return None
    try:
        cid = int(channel_id)
    except (TypeError, ValueError):
        return None

    channel = bot.get_channel(cid)
    if channel:
        return channel
    try:
        return await bot.fetch_channel(cid)
    except Exception as e:
        log.warning("[DiscordResource] Failed to fetch channel %s: %s", cid, e)
        return None


def build_ping_prefix(ping_role_id: Any) -> str:
    """Builds a Discord role mention prefix if ping_role_id is a valid positive integer."""
    if ping_role_id and str(ping_role_id).isdigit() and int(ping_role_id) > 0:
        return f"{PING} <@&{int(ping_role_id)}> "
    return ""


async def create_event_temp_role(
    bot: discord.Client,
    guild_id: int | str | None,
    event_id: str,
    title: str | None,
    start_time: int | float | None = None,
) -> int | None:
    """Creates a mentionable temporary Discord role for an event and returns its ID."""
    if not guild_id:
        return None
    try:
        guild = bot.get_guild(int(guild_id))
    except (TypeError, ValueError):
        return None
    if not guild:
        return None

    clean_title = (title or "Event")[:30]
    date_str = ""
    try:
        ts = float(start_time or 0)
        if ts:
            date_str = datetime.datetime.fromtimestamp(ts).strftime("%m%d")
    except Exception as e:
        log.debug("[DiscordResource] temp role date_str parse: %s", e)

    role_name = f"{clean_title} - {date_str}" if date_str else clean_title
    try:
        new_role = await guild.create_role(
            name=role_name,
            mentionable=True,
            reason=f"Nexus Event: {event_id}",
        )
        log.info("[DiscordResource] Created temp role %s (%s) for event %s", new_role.name, new_role.id, event_id)
        return new_role.id
    except Exception as e:
        log.error("[DiscordResource] Failed to create temp role for %s: %s", event_id, e)
        return None


async def sync_member_temp_role(
    guild: discord.Guild | None,
    member: Any,
    temp_role_id: int | str | None,
    should_have: bool,
    event_id: str,
    reason: str | None = None,
) -> bool:
    """Adds or removes a temporary event role on a guild member if permissions allow."""
    if not guild or not temp_role_id or not isinstance(member, discord.Member):
        return False
    if not guild.me.guild_permissions.manage_roles:
        log.warning(
            "[DiscordResource] Missing 'Manage Roles' permission to handle temp role %s in guild %s",
            temp_role_id,
            guild.id,
        )
        return False

    try:
        role = guild.get_role(int(temp_role_id))
    except (TypeError, ValueError):
        return False
    if not role:
        return False

    try:
        if should_have:
            if role not in member.roles:
                await member.add_roles(role, reason=reason or f"RSVP positive: {event_id}")
                log.info("[RSVP] Added role %s to %s for event %s", temp_role_id, member.id, event_id)
        else:
            if role in member.roles:
                await member.remove_roles(role, reason=reason or f"RSVP negative/left: {event_id}")
                log.info("[RSVP] Removed role %s from %s for event %s", temp_role_id, member.id, event_id)
        return True
    except Exception as e:
        log.error("[RSVP] Role management error for %s: %s", event_id, e)
        return False


async def assign_temp_role_to_user(
    guild: discord.Guild | None,
    user_id: int,
    temp_role_id: int | str | None,
    event_id: str,
    reason: str | None = None,
) -> bool:
    """Resolves a guild member by ID and assigns the event's temporary role."""
    if not guild or not temp_role_id:
        return False
    member = guild.get_member(user_id)
    if not member:
        try:
            member = await guild.fetch_member(user_id)
        except Exception:
            return False
    return await sync_member_temp_role(
        guild=guild,
        member=member,
        temp_role_id=temp_role_id,
        should_have=True,
        event_id=event_id,
        reason=reason,
    )


async def delete_event_temp_role(
    guild: discord.Guild | None,
    temp_role_id: int | str | None,
    event_id: str,
    reason: str | None = None,
) -> bool:
    """
    Deletes a temporary Discord role for an event.
    Returns True if the role was deleted or no longer exists; False if guild/permissions
    are unavailable or deletion failed transiently.
    """
    if not temp_role_id:
        return True
    if not guild:
        log.warning("[DiscordResource] Guild not available to delete temp role %s for event %s", temp_role_id, event_id)
        return False
    if not guild.me.guild_permissions.manage_roles:
        log.warning(
            "[DiscordResource] Missing 'Manage Roles' permission to delete role %s in guild %s",
            temp_role_id,
            guild.id,
        )
        return False

    try:
        role = guild.get_role(int(temp_role_id))
        if role:
            await role.delete(reason=reason or f"Event {event_id} cleaned up")
            log.info("[DiscordResource] Deleted temp role %s for event %s", temp_role_id, event_id)
        else:
            log.debug("[DiscordResource] Temp role %s not found in guild %s (already deleted)", temp_role_id, guild.id)
        return True
    except discord.NotFound:
        log.debug("[DiscordResource] Temp role %s 404 NotFound in guild %s", temp_role_id, guild.id)
        return True
    except Exception as e:
        log.error("[DiscordResource] Failed to delete role %s for event %s: %s", temp_role_id, event_id, e)
        return False


async def create_event_discussion_thread(
    msg: discord.Message,
    event_id: str,
    event_data: dict[str, Any],
    start_time: int | float | None = None,
    lobby_mode: bool = False,
) -> int | None:
    """Creates a discussion thread on the published event message and persists thread_id to extra_data."""
    try:
        title = event_data.get("title") or "Event"
        thread_name = title
        if start_time and not lobby_mode:
            dt = datetime.datetime.fromtimestamp(float(start_time))
            thread_name = f"{title} - {dt.strftime('%m/%d')}"

        thread = await msg.create_thread(name=thread_name[:100])
        extra_dto = parse_extra_data(event_data.get("extra_data"))
        extra_dto.thread_id = thread.id
        event_data["extra_data"] = extra_dto.to_json()
        await database.update_active_event(event_id, event_data)
        log.info("[DiscordResource] Created thread '%s' for event %s", thread_name, event_id)
        return thread.id
    except Exception as e:
        log.error("[DiscordResource] Failed to create thread for event %s: %s", event_id, e)
        return None


def iter_view_buttons(
    view: discord.ui.LayoutView | discord.ui.View,
) -> list[discord.ui.Button]:
    """Collects all Button items from a Discord UI View or Components V2 Container tree."""
    buttons: list[discord.ui.Button] = []
    for child in getattr(view, "children", []):
        if isinstance(child, discord.ui.Container):
            for row_item in child.children:
                if isinstance(row_item, discord.ui.ActionRow):
                    for item in row_item.children:
                        if isinstance(item, discord.ui.Button):
                            buttons.append(item)
                elif isinstance(row_item, discord.ui.Button):
                    buttons.append(row_item)
        elif isinstance(child, discord.ui.ActionRow):
            for item in child.children:
                if isinstance(item, discord.ui.Button):
                    buttons.append(item)
        elif isinstance(child, discord.ui.Button):
            buttons.append(child)
    return buttons


def disable_view_buttons(
    view: discord.ui.LayoutView | discord.ui.View,
    keep_prefixes: Iterable[str] = (),
) -> None:
    """Disables buttons inside a Discord UI View / Components V2 Container tree."""
    prefixes = tuple(keep_prefixes)
    for btn in iter_view_buttons(view):
        cid = btn.custom_id or ""
        if prefixes and cid.startswith(prefixes):
            continue
        btn.disabled = True

