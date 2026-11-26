"""Action handlers for live event card lifecycle operations (edit, cancel, delete)."""

from __future__ import annotations

import datetime
from collections.abc import Callable
from typing import Any

import discord
from dateutil import tz

import database
from database import DEFAULT_TIMEZONE
from services.discord_resource_service import disable_view_buttons
from services.event_service import remove_events_with_cleanup
from utils.logger import log
from utils.view_registry import get_view

from ..notifications import send_status_notification


def determine_wizard_type(db_event: dict[str, Any]) -> str:
    """Determines the wizard mode ('lobby', 'single', or 'series') from an event record."""
    if db_event.get("lobby_mode"):
        return "lobby"
    config_name = db_event.get("config_name")
    return "single" if not config_name or config_name == "manual" else "series"


async def open_event_wizard(
    bot: discord.Client,
    interaction: discord.Interaction,
    db_event: dict[str, Any],
    bulk_ids: list[str] | None = None,
) -> None:
    """Prepares formatted datetime strings and opens the EventWizardView for editing."""
    local_tz = tz.gettz(db_event.get("timezone", DEFAULT_TIMEZONE))
    if db_event.get("start_time"):
        start_dt = datetime.datetime.fromtimestamp(db_event["start_time"], tz=local_tz)
        db_event["start_str"] = start_dt.strftime("%Y-%m-%d %H:%M")

    if db_event.get("end_time"):
        end_dt = datetime.datetime.fromtimestamp(db_event["end_time"], tz=local_tz)
        db_event["end_str"] = end_dt.strftime("%Y-%m-%d %H:%M")
    else:
        db_event["end_str"] = ""

    wtype = determine_wizard_type(db_event)

    wizard_view_cls = get_view("event_wizard")
    if wizard_view_cls is None:
        raise RuntimeError("EventWizardView is not registered.")

    view = wizard_view_cls(
        bot,
        interaction.user.id,
        existing_data=db_event,
        is_edit=True,
        guild_id=interaction.guild_id,
        bulk_ids=bulk_ids,
        wizard_type=wtype,
    )
    await view.refresh_message(interaction, send_followup=True)


async def cancel_event_from_card(
    bot: discord.Client,
    event_id: str,
    view: Any,
    interaction: discord.Interaction,
    notify_fn: Callable[..., Any] | None = None,
) -> None:
    """Marks an event as cancelled, disables card buttons, and sends notifications."""
    await database.update_event_status(event_id, "cancelled")
    if not view.event_conf:
        view.event_conf = {}
    view.event_conf["status"] = "cancelled"
    await view.prepare()
    disable_view_buttons(view)
    if interaction.message:
        await interaction.message.edit(view=view)

    db_ev = await database.get_active_event(event_id)
    if db_ev:
        notifier = notify_fn or send_status_notification
        await notifier(bot, event_id, db_ev, "cancelled", interaction.guild_id)
    log.info("Event %s cancelled by %s", event_id, interaction.user)


async def delete_event_from_card(
    bot: discord.Client,
    event_id: str,
    view: Any,
    interaction: discord.Interaction,
) -> None:
    """Deletes an event (and its temp role) and updates the card to its deleted state."""
    db_event = await database.get_active_event(event_id, interaction.guild_id)
    target = db_event if db_event else {"event_id": event_id}
    await remove_events_with_cleanup(
        bot,
        [target],
        interaction.guild,
        actor=interaction.user,
        update_cards=False,
    )

    if not view.event_conf:
        view.event_conf = {}
    view.event_conf["status"] = "deleted"

    new_view = view.__class__(bot, event_id, view.event_conf)
    await new_view.prepare()
    disable_view_buttons(new_view)

    if interaction.response.is_done():
        await interaction.edit_original_response(content=None, embeds=[], view=new_view)
    else:
        await interaction.response.edit_message(content=None, embeds=[], view=new_view)
    log.info("Event %s deleted by %s", event_id, interaction.user)

