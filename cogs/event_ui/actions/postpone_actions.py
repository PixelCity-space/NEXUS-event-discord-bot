"""Action handlers for postponing and rescheduling events from PostponeModal."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

import discord
from dateutil import parser, tz

import database
from database import DEFAULT_TIMEZONE
from services.discord_resource_service import (
    build_ping_prefix,
    disable_view_buttons,
    resolve_discord_channel,
)
from services.notification_service import resolve_target_recipients, send_event_alert
from utils.emojis import PING, SYNC
from utils.i18n import t
from utils.view_registry import get_view

from ..notifications import send_status_notification


def parse_reschedule_times(
    start_raw: str,
    end_raw: str = "",
    timezone_name: str = DEFAULT_TIMEZONE,
) -> tuple[int | None, int | None, str | None]:
    """
    Parses start and optional end time strings in the configured timezone.
    Returns (start_ts, end_ts, error_translation_key).
    """
    local_tz = tz.gettz(timezone_name)
    try:
        start_dt = parser.parse(start_raw).replace(tzinfo=local_tz)
        start_ts = int(start_dt.timestamp())
    except Exception:
        return None, None, "ERR_INVALID_START"

    end_ts: int | None = None
    if end_raw:
        try:
            end_dt = parser.parse(end_raw).replace(tzinfo=local_tz)
            end_ts = int(end_dt.timestamp())
        except Exception:
            return None, None, "ERR_INVALID_END"

    return start_ts, end_ts, None


async def postpone_event_indefinitely(
    bot: discord.Client,
    event_id: str,
    db_event: dict[str, Any],
    parent_view: Any,
    interaction: discord.Interaction,
    notify_fn: Callable[..., Any] | None = None,
) -> None:
    """Marks an event as postponed without posting a replacement card."""
    db_event["status"] = "postponed"
    await database.update_active_event(event_id, db_event)

    if not parent_view.event_conf:
        parent_view.event_conf = {}
    parent_view.event_conf["status"] = "postponed"
    await parent_view.prepare()
    disable_view_buttons(parent_view, keep_prefixes=("resched_",))

    if interaction.message:
        await interaction.message.edit(view=parent_view)

    notifier = notify_fn or send_status_notification
    await notifier(bot, event_id, db_event, "postponed", interaction.guild_id)


async def reschedule_event_with_new_card(
    bot: discord.Client,
    event_id: str,
    db_event: dict[str, Any],
    start_ts: int,
    end_ts: int | None,
    parent_view: Any,
    interaction: discord.Interaction,
) -> None:
    """Updates event timestamps, disables old card, posts new rescheduled card, and notifies attendees."""
    db_event["start_time"] = start_ts
    if end_ts:
        db_event["end_time"] = end_ts
    db_event["status"] = "rescheduled"
    await database.update_active_event(event_id, db_event)

    if not parent_view.event_conf:
        parent_view.event_conf = {}
    parent_view.event_conf["status"] = "rescheduled"
    parent_view.event_conf["start_time"] = start_ts
    if end_ts:
        parent_view.event_conf["end_time"] = end_ts

    await parent_view.prepare()
    disable_view_buttons(parent_view)

    if interaction.message:
        await interaction.message.edit(view=parent_view)

    # Post the new rescheduled active card
    channel = await resolve_discord_channel(bot, db_event["channel_id"])
    send_fn = getattr(channel, "send", None)
    if callable(send_fn):
        dynamic_card_cls = get_view("dynamic_card")
        if dynamic_card_cls is None:
            raise RuntimeError("DynamicEventView is not registered.")
        new_view = dynamic_card_cls(bot, event_id, db_event)
        await new_view.prepare()

        ping_prefix = build_ping_prefix(db_event.get("ping_role"))
        new_msg = await send_fn(
            content=f"{ping_prefix}{SYNC} **{t('MSG_RESCHEDULED_BROADCAST', guild_id=interaction.guild_id)}**",
            view=new_view,
        )
        await database.set_event_message(event_id, new_msg.id)

    # Notify participants via NotificationService (respects DM rate-limit semaphore)
    notify_type = await database.get_guild_setting(
        interaction.guild_id, "status_notification_type", default="none"
    )
    notify_type = (notify_type or "none").lower()
    if notify_type in ("dm", "both"):
        rsvps = await database.get_rsvps(event_id)
        target_user_ids = resolve_target_recipients(
            bot=bot,
            db_event=db_event,
            target_raw="all",
            rsvps=rsvps,
            active_set={},
        )
        if target_user_ids:
            notification_msg = f"{PING} {t('MSG_RESCHEDULED_BROADCAST', guild_id=interaction.guild_id)}"
            await send_event_alert(
                bot=bot,
                channel_id=None,
                target_user_ids=target_user_ids,
                method="dm",
                dm_content=notification_msg,
                include_target_mentions=False,
            )

