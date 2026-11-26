"""Pure event wizard validation, payload preparation, and capacity warning helpers."""

from __future__ import annotations

import datetime
import time
from typing import Any

from dateutil import parser, tz

from database import DEFAULT_TIMEZONE
from utils.extra_data import parse_extra_data
from utils.i18n import t
from utils.lobby_utils import effective_lobby_capacity, role_limits_from_extra
from utils.offset_parse import parse_offset

from .rsvp_service import resolve_positive_statuses


def validate_wizard_for_preview(
    wizard_type: str,
    steps_completed: dict[str, bool],
    data: dict[str, Any],
    guild_id: Any,
) -> str | None:
    """
    Validates wizard completion and recurrence rules before generating a preview.
    Returns a localized error message string if invalid, or None if valid.
    """
    if wizard_type in ("single", "lobby"):
        if not steps_completed.get("step1"):
            return t("ERR_FILL_STEP1", guild_id=guild_id)
    else:
        if not steps_completed.get("step1") or not steps_completed.get("step2"):
            return t("ERR_FILL_STEPS_1_2", guild_id=guild_id)

    if wizard_type == "series":
        rtype = data.get("recurrence_type")
        if rtype == "custom" and not data.get("custom_days"):
            return t("ERR_FILL_CUSTOM_DAYS", guild_id=guild_id)
        if rtype == "relative":
            rel_combo = data.get("relative_combo", [])
            if len(rel_combo) != 2:
                return t("ERR_FILL_RELATIVE", guild_id=guild_id)
            has_wk = any(c.startswith("wk_") for c in rel_combo)
            has_day = any(c.startswith("day_") for c in rel_combo)
            if not (has_wk and has_day):
                return t("ERR_FILL_RELATIVE_MIX", guild_id=guild_id)

    return None


def sanitize_wizard_data(data: dict[str, Any]) -> dict[str, Any]:
    """Normalizes wizard data dictionary values to DB/preview-safe primitives."""
    clean_data: dict[str, Any] = {}
    for k, v in data.items():
        if isinstance(v, (str, int, float, bool)) or v is None:
            clean_data[k] = v
        elif isinstance(v, list):
            clean_data[k] = ",".join(str(i) for i in v)
        else:
            clean_data[k] = str(v)
    return clean_data


def prepare_lobby_payload(
    data: dict[str, Any],
    active_set: dict[str, Any],
    compute_expiry: bool = False,
) -> bool:
    """
    Validates lobby capacity and populates lobby-mode fields on `data`.
    Returns True if lobby capacity is valid, False otherwise.
    """
    rl = role_limits_from_extra(data.get("extra_data"))
    cap = effective_lobby_capacity(int(data.get("max_accepted") or 0), active_set, rl)
    if cap is None:
        return False

    data["lobby_mode"] = True
    data["start_time"] = None
    data["end_time"] = None
    data["use_waiting_list"] = False
    data["reminder_offsets"] = []

    if compute_expiry:
        off = parse_offset(str(data.get("lobby_expire_offset") or "12h"))
        data["lobby_expires_at"] = time.time() + off.total_seconds()
        data["lobby_remind_on_fill"] = (
            (data.get("reminder_type") or "none").lower() not in ("none", "")
        )

    return True


def parse_wizard_event_times(data: dict[str, Any]) -> tuple[float, float | None]:
    """
    Parses `start_str` and optional `end_str` using `timezone` into Unix timestamps.
    Raises ValueError/Exception if parsing fails.
    """
    local_tz = tz.gettz(str(data.get("timezone") or DEFAULT_TIMEZONE))
    base_now = datetime.datetime.now(local_tz)

    start_dt = parser.parse(str(data["start_str"]), default=base_now).replace(tzinfo=local_tz)
    start_ts = start_dt.timestamp()

    end_ts: float | None = None
    if data.get("end_str"):
        end_dt = parser.parse(str(data["end_str"]), default=start_dt).replace(tzinfo=local_tz)
        end_ts = end_dt.timestamp()

    return start_ts, end_ts


def compute_role_limit_mismatch_warning(
    data: dict[str, Any],
    active_set: dict[str, Any],
    guild_id: Any,
) -> str:
    """Computes a localized warning if role slot limits do not match global max_accepted."""
    global_max = int(data.get("max_accepted") or 0)
    extra_dto = parse_extra_data(data.get("extra_data"))
    role_limits_overrides = extra_dto.role_limits
    pos_statuses = resolve_positive_statuses(active_set)

    role_sum = 0
    for opt in active_set.get("options", []):
        rid = opt["id"]
        if rid in pos_statuses:
            limit = role_limits_overrides.get(rid, opt.get("max_slots", 0))
            role_sum += limit or 0

    if global_max > 0 and role_sum > 0 and global_max != role_sum:
        warning = t(
            "WARN_ROLE_LIMIT_MISMATCH",
            guild_id=guild_id,
            role_sum=role_sum,
            global_max=global_max,
            default=f"\n\n**Warning:** The sum of roles (**{role_sum}**) does not match the global limit (**{global_max}**).",
        )
        if role_sum < global_max:
            warning += "\n" + t("WARN_ROLE_LIMIT_UNDER", guild_id=guild_id, role_sum=role_sum)
        else:
            warning += "\n" + t("WARN_ROLE_LIMIT_OVER", guild_id=guild_id, global_max=global_max)
        return warning

    return ""
