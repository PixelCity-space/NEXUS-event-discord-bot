import uuid

import discord

from cogs.event_ui import DynamicEventView
from services.wizard_service import (
    compute_role_limit_mismatch_warning,
    parse_wizard_event_times,
    prepare_lobby_payload,
    sanitize_wizard_data,
    validate_wizard_for_preview,
)
from utils.i18n import t
from utils.logger import log
from utils.templates import get_active_set


async def process_save_preview(wizard_view, interaction: discord.Interaction):
    """Processes the Save & Preview logic and renders the preview card."""
    err_msg = validate_wizard_for_preview(
        wizard_view.wizard_type,
        wizard_view.steps_completed,
        wizard_view.data,
        wizard_view.guild_id,
    )
    if err_msg:
        await interaction.response.send_message(err_msg, ephemeral=True)
        return

    wizard_view.data = sanitize_wizard_data(wizard_view.data)

    active_set = get_active_set(wizard_view.data.get("icon_set", "standard"))

    if wizard_view.wizard_type == "lobby":
        if not prepare_lobby_payload(wizard_view.data, active_set, compute_expiry=False):
            await interaction.response.send_message(
                t("ERR_LOBBY_CAP_INVALID", guild_id=wizard_view.guild_id), ephemeral=True
            )
            return
    else:
        try:
            start_ts, end_ts = parse_wizard_event_times(wizard_view.data)
            wizard_view.data["start_time"] = start_ts
            wizard_view.data["end_time"] = end_ts
        except Exception as e:
            await interaction.response.send_message(
                t("ERR_DATE_TZ", guild_id=wizard_view.guild_id, e=str(e)), ephemeral=True
            )
            return

    await interaction.response.defer(ephemeral=True)

    try:
        event_id = str(wizard_view.data.get("event_id") or str(uuid.uuid4())[:8])
        wizard_view.data["event_id"] = event_id

        if wizard_view.is_edit:
            if "creator_id" not in wizard_view.data:
                wizard_view.data["creator_id"] = str(wizard_view.creator_id)
        else:
            wizard_view.data["creator_id"] = str(wizard_view.data.get("creator_id") or wizard_view.creator_id)
            wizard_view.data["guild_id"] = wizard_view.guild_id

            target_channel_id = interaction.channel_id
            if wizard_view.data.get("channel_id") and str(wizard_view.data["channel_id"]).isdigit():
                target_channel_id = int(wizard_view.data["channel_id"])

            wizard_view.data["target_channel_id"] = target_channel_id

        wizard_view.can_publish = True

        view = DynamicEventView(wizard_view.bot, event_id, wizard_view.data, is_preview=True)
        await view.prepare()

        warning = compute_role_limit_mismatch_warning(wizard_view.data, active_set, wizard_view.guild_id)
        preview_text = t("MSG_SAVED_PREVIEW", guild_id=wizard_view.guild_id) + warning
        if preview_text:
            await interaction.followup.send(preview_text, ephemeral=True)
        await interaction.followup.send(view=view, ephemeral=True)
        await wizard_view.refresh_message(interaction)
    except Exception as e:
        log.error(f"Error in process_save_preview: {e}", exc_info=True)
        try:
            await interaction.followup.send(
                f"{t('ERR_CRITICAL_WIZARD', guild_id=wizard_view.guild_id)}: `{e}`",
                ephemeral=True,
            )
        except Exception as send_err:
            log.error(f"process_save_preview followup failed: {send_err}")
