import asyncio

import discord

import database
from cogs.event_ui import DynamicEventView
from services.discord_resource_service import (
    build_ping_prefix,
    create_event_discussion_thread,
    create_event_temp_role,
    resolve_discord_channel,
)
from services.wizard_service import prepare_lobby_payload
from utils.i18n import t
from utils.logger import log
from utils.templates import get_active_set


async def process_publish(wizard_view, interaction: discord.Interaction):
    """Handles the final publish and persistence of an event to Discord and Database."""
    await interaction.response.defer(ephemeral=True)
    event_id = wizard_view.data["event_id"]

    try:
        if wizard_view.wizard_type == "lobby":
            active_set = get_active_set(wizard_view.data.get("icon_set", "standard"))
            if not prepare_lobby_payload(wizard_view.data, active_set, compute_expiry=True):
                await interaction.followup.send(
                    t("ERR_LOBBY_CAP_INVALID", guild_id=wizard_view.guild_id), ephemeral=True
                )
                return

        if wizard_view.data.get("use_temp_role") and not wizard_view.data.get("temp_role_id"):
            role_id = await create_event_temp_role(
                bot=wizard_view.bot,
                guild_id=wizard_view.guild_id,
                event_id=event_id,
                title=wizard_view.data.get("title"),
                start_time=wizard_view.data.get("start_time"),
            )
            if role_id:
                wizard_view.data["temp_role_id"] = role_id

        target_chan = interaction.channel
        if wizard_view.data.get("channel_id") and str(wizard_view.data["channel_id"]).isdigit():
            resolved = await resolve_discord_channel(wizard_view.bot, wizard_view.data["channel_id"])
            if resolved:
                target_chan = resolved

        if wizard_view.is_edit:
            if wizard_view.bulk_ids:
                await database.update_active_events_metadata_bulk(wizard_view.bulk_ids, wizard_view.data)
            else:
                await database.update_active_event(event_id, wizard_view.data)
        else:
            existing = await database.get_active_event(event_id, wizard_view.guild_id)
            target_cid = target_chan.id if target_chan else interaction.channel_id
            if not target_cid:
                raise ValueError("No target channel ID available for event creation.")
            if not existing:
                await database.create_active_event(
                    guild_id=wizard_view.guild_id,
                    event_id=event_id,
                    config_name=str(wizard_view.data.get("config_name") or "manual"),
                    channel_id=target_cid,
                    start_time=wizard_view.data["start_time"],
                    data=wizard_view.data,
                )
            else:
                await database.update_active_event(event_id, wizard_view.data)

        if wizard_view.is_edit:
            target_ids = wizard_view.bulk_ids if wizard_view.bulk_ids else [event_id]
            sem = asyncio.Semaphore(4)

            async def _update_card_message(eid: str) -> None:
                async with sem:
                    curr_db_event = await database.get_active_event(eid, wizard_view.guild_id)
                    if curr_db_event and curr_db_event.get("message_id") and curr_db_event.get("channel_id"):
                        channel = wizard_view.bot.get_channel(curr_db_event["channel_id"])
                        fetch_fn = getattr(channel, "fetch_message", None)
                        if callable(fetch_fn):
                            try:
                                msg = await fetch_fn(curr_db_event["message_id"])
                                view = DynamicEventView(wizard_view.bot, eid, wizard_view.data)
                                await view.prepare(db_event=curr_db_event)
                                await msg.edit(view=view)
                            except Exception as e:
                                log.error(f"Error updating message {eid}: {e}")

            await asyncio.gather(*(_update_card_message(eid) for eid in target_ids))

            msg_text = (
                t("MSG_BULK_UPDATE_DONE", guild_id=wizard_view.guild_id)
                if wizard_view.bulk_ids
                else t("MSG_UPDATED", guild_id=wizard_view.guild_id)
            )
            await interaction.followup.send(msg_text, ephemeral=True)
        else:
            send_fn = getattr(target_chan, "send", None)
            if target_chan is None or not callable(send_fn):
                raise ValueError("Target channel is unavailable for publishing.")

            view = DynamicEventView(wizard_view.bot, event_id, wizard_view.data)
            await view.prepare()

            ping_prefix = build_ping_prefix(wizard_view.data.get("ping_role"))
            promo_msg = t("MSG_DEFAULT_PROMO", guild_id=wizard_view.guild_id)
            promo_content = f"{ping_prefix}{promo_msg}".strip()

            if promo_content:
                await send_fn(content=promo_content)

            msg = await send_fn(view=view)
            await database.set_event_message(event_id, msg.id)
            wizard_view.bot.add_view(view)

            if wizard_view.data.get("use_threads"):
                await create_event_discussion_thread(
                    msg=msg,
                    event_id=event_id,
                    event_data=wizard_view.data,
                    start_time=wizard_view.data.get("start_time"),
                    lobby_mode=bool(wizard_view.data.get("lobby_mode")),
                )

            await interaction.followup.send(
                t("MSG_PUBLISHED_IN_CHANNEL", guild_id=wizard_view.guild_id, channel_id=target_chan.id),
                ephemeral=True,
            )

        if wizard_view.data.get("draft_id"):
            await database.delete_draft(wizard_view.data.get("draft_id"), wizard_view.guild_id)

        await interaction.delete_original_response()
        wizard_view.stop()
    except Exception as e:
        log.error(f"[Wizard] Publish failed: {e}", exc_info=True)
        await interaction.followup.send(
            t("ERR_PUBLISH_FAILED", guild_id=wizard_view.guild_id, e=str(e)),
            ephemeral=True,
        )
