"""Discord UI option and status-text builders for the Event Wizard."""

from __future__ import annotations

from typing import Any

import discord

from utils.emoji_utils import make_select_option, to_emoji
from utils.emojis import (
    ERROR,
    INFO,
    REC_BIWEEKLY,
    REC_CUSTOM,
    REC_DAILY,
    REC_MONTHLY,
    REC_RELATIVE,
    REC_WEEKDAYS,
    REC_WEEKENDS,
    REC_WEEKLY,
    SUCCESS,
)
from utils.i18n import t
from utils.templates import ICON_SET_TEMPLATES


def build_icon_set_options(
    guild_id: int | None,
    current_set: str,
    db_sets: list[dict[str, Any]],
) -> list[discord.SelectOption]:
    """Builds Discord SelectOption items for built-in and guild custom icon sets."""
    options: list[discord.SelectOption] = []
    for k, v in ICON_SET_TEMPLATES.items():
        label = t(v["label_key"], guild_id=guild_id)
        options.append(
            make_select_option(
                label=label[:100],
                value=k,
                emoji=to_emoji(v["emoji"]) or None,
                default=(current_set == k),
            )
        )

    for s in db_sets:
        if s["set_id"] in ICON_SET_TEMPLATES:
            continue
        options.append(
            make_select_option(
                label=s["name"][:100],
                value=s["set_id"],
                default=(current_set == s["set_id"]),
            )
        )
    return options


def build_recurrence_options(
    guild_id: int | None,
    current_rec: str,
) -> list[discord.SelectOption]:
    """Builds Discord SelectOption items for recurring schedule types."""
    rec_types = [
        ("daily", REC_DAILY),
        ("weekly", REC_WEEKLY),
        ("monthly", REC_MONTHLY),
        ("biweekly", REC_BIWEEKLY),
        ("weekdays", REC_WEEKDAYS),
        ("weekends", REC_WEEKENDS),
        ("custom", REC_CUSTOM),
        ("relative", REC_RELATIVE),
    ]
    return [
        make_select_option(
            label=t(f"SEL_REC_{k.upper()}", guild_id=guild_id),
            value=k,
            emoji=to_emoji(e),
            default=(current_rec == k),
        )
        for k, e in rec_types
    ]


def format_wizard_status_text(
    guild_id: int | None,
    wizard_type: str,
    steps_completed: dict[str, bool],
    data: dict[str, Any],
) -> str:
    """Renders summary status lines for wizard steps."""
    s1 = SUCCESS if steps_completed["step1"] else ERROR
    opt_text = f"{INFO} {t('LBL_OPTIONAL', guild_id=guild_id)}"

    line1 = f"{t('STATUS_STEP1_EMOJI', guild_id=guild_id)} {t('STATUS_STEP1_LBL', guild_id=guild_id)}: {s1}"

    if wizard_type in ("single", "lobby"):
        s2 = SUCCESS if data.get("step2_opened") else opt_text
        line2 = f"{t('STATUS_STEP2_EMOJI', guild_id=guild_id)} {t('STATUS_STEP2_LBL', guild_id=guild_id)}: {s2}"
        return f"{line1}\n{line2}"

    s2 = SUCCESS if steps_completed.get("step2") else ERROR
    s3 = SUCCESS if data.get("step3_opened") else opt_text
    line2 = f"{t('STATUS_STEP2_EMOJI', guild_id=guild_id)} {t('STATUS_STEP2_SERIES_LBL', guild_id=guild_id)}: {s2}"
    line3 = f"{t('STATUS_STEP3_EMOJI', guild_id=guild_id)} {t('STATUS_STEP3_LBL', guild_id=guild_id)}: {s3}"
    return f"{line1}\n{line2}\n{line3}"

