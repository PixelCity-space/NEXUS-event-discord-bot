import discord

import database
from utils.i18n import t
from utils.view_registry import register_view

from ..actions.postpone_actions import (
    parse_reschedule_times,
    postpone_event_indefinitely,
    reschedule_event_with_new_card,
)
from ..notifications import send_status_notification


@register_view("postpone_modal")
class PostponeModal(discord.ui.Modal):
    """Modal for postponing or rescheduling an event with new date/time inputs."""

    def __init__(self, bot, event_id: str, parent_view, guild_id: int):
        super().__init__(title=t("MODAL_POSTPONE_TITLE", guild_id=guild_id), timeout=300)
        self.bot = bot
        self.event_id = event_id
        self.parent_view = parent_view

        self.start_input = discord.ui.TextInput(
            label=t("MODAL_POSTPONE_START", guild_id=guild_id),
            placeholder=t("PH_POSTPONE_START_EXAMPLE", guild_id=guild_id),
            required=False,
        )
        self.add_item(self.start_input)

        self.end_input = discord.ui.TextInput(
            label=t("MODAL_POSTPONE_END", guild_id=guild_id),
            placeholder=t("PH_POSTPONE_END_EXAMPLE", guild_id=guild_id),
            required=False,
        )
        self.add_item(self.end_input)

    async def on_submit(self, interaction: discord.Interaction):
        await interaction.response.defer()

        row = await database.get_active_event(self.event_id)
        if not row:
            return await interaction.followup.send(
                t("ERR_EV_NOT_FOUND", guild_id=interaction.guild_id), ephemeral=True
            )
        db_event = dict(row)

        start_raw = self.start_input.value.strip()
        if not start_raw:
            await postpone_event_indefinitely(
                bot=self.bot,
                event_id=self.event_id,
                db_event=db_event,
                parent_view=self.parent_view,
                interaction=interaction,
                notify_fn=send_status_notification,
            )
            return await interaction.followup.send(
                t("MSG_STATUS_UPDATED", guild_id=interaction.guild_id, status="postponed"),
                ephemeral=True,
            )

        start_ts, end_ts, err_key = parse_reschedule_times(start_raw, self.end_input.value)
        if err_key or start_ts is None:
            return await interaction.followup.send(
                t(err_key or "ERR_INVALID_START", guild_id=interaction.guild_id),
                ephemeral=True,
            )

        await reschedule_event_with_new_card(
            bot=self.bot,
            event_id=self.event_id,
            db_event=db_event,
            start_ts=start_ts,
            end_ts=end_ts,
            parent_view=self.parent_view,
            interaction=interaction,
        )
        await interaction.followup.send(
            t("MSG_RESCHEDULE_DONE", guild_id=interaction.guild_id),
            ephemeral=True,
        )
        return None
