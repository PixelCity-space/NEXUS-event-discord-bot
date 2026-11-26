from typing import Any

import discord

import database
from services.discord_resource_service import delete_event_temp_role
from utils.enums import EventStatus


async def check_role_cleanup(bot: discord.Client, db_event: dict[str, Any], now: float) -> None:
    """Deletes temporary Discord roles once the event has finished or been cancelled/closed."""
    temp_role_id = db_event.get("temp_role_id")
    if not temp_role_id:
        return

    should_delete = False
    end_ts = db_event.get("end_time")
    start_ts = db_event.get("start_time")
    status = db_event.get("status") or EventStatus.ACTIVE
    lobby_mode = bool(db_event.get("lobby_mode"))

    if status in (EventStatus.CLOSED, EventStatus.CANCELLED, EventStatus.DELETED, EventStatus.LOBBY_EXPIRED, EventStatus.ENDED):
        should_delete = True
    elif lobby_mode:
        if start_ts is None:
            should_delete = False
        elif end_ts and now > end_ts or not end_ts and start_ts is not None and now > (float(start_ts) + 14400):
            should_delete = True
    else:
        if start_ts is not None and (end_ts and now > end_ts or not end_ts and now > (float(start_ts) + 14400)):
            should_delete = True

    if should_delete:
        guild = bot.get_guild(int(db_event["guild_id"]))
        role_cleaned = await delete_event_temp_role(
            guild=guild,
            temp_role_id=temp_role_id,
            event_id=db_event["event_id"],
            reason=f"Event {db_event['event_id']} finished/closed.",
        )

        # Only clear from DB if the role was successfully deleted or no longer exists
        if role_cleaned:
            await database.clear_event_temp_role(db_event["event_id"])
