import uuid
from typing import Any

import discord

import database
from database import DEFAULT_TIMEZONE
from utils.discord_utils import resolve_channel
from utils.extra_data import parse_extra_data
from utils.i18n import t
from utils.normalizers import normalize_rsvp_allowed_role_ids_value


class WizardState:
    """Manages event wizard form state, default settings, and draft persistence."""

    def __init__(
        self,
        bot: discord.Client,
        creator_id: int,
        guild_id: int | None = None,
        existing_data: dict[str, Any] | None = None,
        is_edit: bool = False,
        bulk_ids: list[str] | None = None,
        wizard_type: str | None = None,
    ):
        self.bot = bot
        self.creator_id = creator_id
        self.guild_id = guild_id
        self.is_edit = is_edit
        self.bulk_ids = bulk_ids
        self.data: dict[str, Any] = dict(existing_data or {})

        if wizard_type:
            self.wizard_type = wizard_type
        elif self.data.get("wizard_type"):
            self.wizard_type = self.data["wizard_type"]
        elif self.data.get("lobby_mode"):
            self.wizard_type = "lobby"
        elif self.data.get("recurrence_type") and self.data["recurrence_type"] != "none":
            self.wizard_type = "series"
        else:
            self.wizard_type = "single"

        self.data["wizard_type"] = self.wizard_type
        self.can_publish: bool = False
        self.chan_warning: str = ""
        self.custom_emoji_sets: list[dict[str, Any]] = []

        if self.wizard_type == "lobby":
            s1 = bool(self.data.get("title"))
        elif self.wizard_type in ("single", "series"):
            s1 = bool(self.data.get("title") and self.data.get("start_str"))
        else:
            s1 = bool(self.data.get("title"))

        self.steps_completed: dict[str, bool] = {
            "step1": s1,
            "step2": (bool(self.data.get("recurrence_type")) and self.data.get("recurrence_type") != "none") if self.wizard_type == "series" else True,
            "step3": True,
        }

    async def load_defaults(self) -> None:
        """Loads server defaults, normalizes fields, and resolves channel."""
        if "repost_offset" not in self.data:
            self.data["repost_offset"] = await database.get_guild_setting(self.guild_id, "default_repost_offset", default="12h")
        if "repost_trigger" not in self.data:
            self.data["repost_trigger"] = await database.get_guild_setting(self.guild_id, "default_repost_trigger", default="after_end")
        if "reminder_offset" not in self.data:
            self.data["reminder_offset"] = await database.get_guild_setting(self.guild_id, "default_reminder_offset", default="")
        if "reminder_type" not in self.data:
            self.data["reminder_type"] = await database.get_guild_setting(self.guild_id, "reminder_type", default="none")
        if "reminder_offsets" not in self.data:
            ev_id = self.data.get("event_id")
            if ev_id:
                rem_rows = await database.get_event_reminders(ev_id)
                if rem_rows:
                    self.data["reminder_offsets"] = [r["offset_str"] for r in rem_rows]
                    self.data["reminder_messages"] = [r["custom_message"] for r in rem_rows]
                else:
                    def_ro = self.data.get("reminder_offset") or await database.get_guild_setting(
                        self.guild_id, "default_reminder_offset", default=""
                    )
                    ro_list = [x.strip() for x in (def_ro or "").splitlines() if x.strip()]
                    rt = self.data.get("reminder_type") or await database.get_guild_setting(self.guild_id, "reminder_type", default="none")
                    self.data["reminder_offsets"] = ro_list if rt != "none" else []
                    self.data["reminder_messages"] = []
            else:
                def_ro = await database.get_guild_setting(self.guild_id, "default_reminder_offset", default="")
                ro_list = [x.strip() for x in (def_ro or "").splitlines() if x.strip()]
                rt = self.data.get("reminder_type") or await database.get_guild_setting(
                    self.guild_id, "reminder_type", default="none"
                )
                self.data["reminder_type"] = rt
                self.data["reminder_offsets"] = ro_list if rt != "none" else []
                self.data["reminder_messages"] = []
        if not (self.data.get("reminder_message") or "").strip() and self.data.get("extra_data"):
            ed = parse_extra_data(self.data["extra_data"])
            self.data["reminder_message"] = (
                (ed.custom_reminder_msg or "").strip() or None
            )
        if "color" not in self.data:
            self.data["color"] = await database.get_guild_setting(self.guild_id, "default_color", default="0x40C4FF")
        self.data["rsvp_allowed_role_ids"] = normalize_rsvp_allowed_role_ids_value(
            self.data.get("rsvp_allowed_role_ids")
        )
        if "timezone" not in self.data:
            self.data["timezone"] = await database.get_guild_setting(self.guild_id, "timezone", default=DEFAULT_TIMEZONE)

        if self.wizard_type == "lobby":
            self.data["lobby_mode"] = True
            self.data["use_waiting_list"] = False
            self.data["reminder_offsets"] = []
            if "lobby_expire_offset" not in self.data:
                self.data["lobby_expire_offset"] = "12h"
            if self.is_edit:
                rt = (self.data.get("reminder_type") or "none").strip().lower()
                if rt in ("none", "") and self.data.get("lobby_remind_on_fill", True):
                    g_rt = (
                        await database.get_guild_setting(self.guild_id, "reminder_type", default="none")
                        or "none"
                    ).strip().lower()
                    if g_rt not in ("none", ""):
                        self.data["reminder_type"] = g_rt

        if "max_accepted" not in self.data:
            m = await database.get_guild_setting(self.guild_id, "default_max_participants", default="0")
            self.data["max_accepted"] = int(m) if str(m).isdigit() else 0

        self.chan_warning = ""
        raw_ch = self.data.get("channel_id")
        if not raw_ch:
            raw_ch = await database.get_guild_setting(self.guild_id, "default_event_channel", default="")

        if raw_ch:
            guild = self.bot.get_guild(int(self.guild_id)) if self.guild_id else None
            if guild:
                ch_id = await resolve_channel(guild, raw_ch)
                if ch_id:
                    self.data["channel_id"] = ch_id
                else:
                    self.chan_warning = t("MSG_CHANNEL_NOT_FOUND", guild_id=self.guild_id, name=raw_ch)

        if "use_waiting_list" not in self.data:
            val = await database.get_guild_setting(self.guild_id, "default_use_waiting_list", default="false")
            self.data["use_waiting_list"] = (val or "false").lower() == "true"

        if "use_temp_role" not in self.data:
            val = await database.get_guild_setting(self.guild_id, "default_use_temp_role", default="false")
            self.data["use_temp_role"] = (val or "false").lower() == "true"

        self.custom_emoji_sets = list(await database.get_emoji_sets(self.guild_id))

    async def save_to_draft(self) -> None:
        """Persists the current form state to drafts table."""
        self.can_publish = False
        if not self.data.get("draft_id"):
            self.data["draft_id"] = str(uuid.uuid4())[:8]
        await database.save_draft(
            self.guild_id, self.data["draft_id"], str(self.creator_id),
            self.data.get("title") or "manual", self.data
        )
