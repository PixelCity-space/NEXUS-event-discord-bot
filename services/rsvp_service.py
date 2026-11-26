"""Pure RSVP domain validation, capacity resolution, and atomic DB orchestration."""

from __future__ import annotations

import time
from dataclasses import dataclass
from typing import Any

import database
from utils.cache import cooldown_cache
from utils.enums import EventStatus
from utils.extra_data import parse_extra_data
from utils.rsvp_rules import (  # noqa: F401
    evaluate_rsvp_assignment,
    evaluate_waitlist_promotions,
)

# Shared cooldown cache for RSVP button presses (bounded TTL cache preventing memory leaks)
_rsvp_cooldowns = cooldown_cache
RSVP_COOLDOWN_SECONDS = 60


@dataclass
class RsvpTransitionResult:
    """Structured outcome of an RSVP change attempt."""
    allowed: bool
    error_key: str | None = None
    error_kwargs: dict[str, Any] | None = None
    target_status: str | None = None
    old_status: str | None = None
    is_waitlist: bool = False
    should_promote: bool = False
    is_positive_now: bool = False
    role_limits: dict[str, int] | None = None
    positive_statuses: list[str] | None = None
    rsvps: list[dict[str, Any]] | None = None


def resolve_positive_statuses(active_set: dict[str, Any]) -> list[str]:
    """Resolves the list of positive RSVP status IDs from an icon set definition."""
    positive_statuses = list(active_set.get("positive") or [])
    if not positive_statuses:
        positive_statuses = [o["id"] for o in active_set.get("options", []) if o.get("positive")]
    if not positive_statuses and "positive_count" in active_set:
        cnt = int(active_set["positive_count"])
        positive_statuses = [o["id"] for o in active_set.get("options", [])[:cnt]]
    return positive_statuses


def merge_role_limits(
    active_set: dict[str, Any],
    base_limits: dict[str, Any] | None = None,
) -> dict[str, int]:
    """Merges explicit event role_limits with per-option max_slots defaults."""
    merged: dict[str, int] = dict(base_limits or {})
    for opt in active_set.get("options", []):
        oid = opt.get("id")
        if oid and oid not in merged and opt.get("max_slots"):
            merged[oid] = int(opt["max_slots"])
    return merged


def parse_allowed_role_ids(raw_allowed: Any) -> list[str]:
    """Parses comma-separated role IDs allowed to RSVP."""
    if not raw_allowed:
        return []
    return [x.strip() for x in str(raw_allowed).split(",") if x.strip().isdigit()]


def validate_rsvp_eligibility(
    db_event: dict[str, Any],
    user_id: int,
    guild_id: Any,
    is_member: bool,
    member_role_ids: set[str],
    now: float | None = None,
) -> tuple[str, dict[str, Any]] | None:
    """
    Validates cooldown, event status, lobby expiry, and allowed roles.
    Returns (translation_key, format_kwargs) if rejected, or None if eligible.
    """
    current_time = now if now is not None else time.time()
    event_id = db_event["event_id"]
    gid_chk = guild_id or db_event.get("guild_id")

    # Cooldown check: only enforce when waiting list is explicitly enabled
    if db_event.get("use_waiting_list", False):
        cd_key = (event_id, user_id)
        last_press = float(_rsvp_cooldowns.get(cd_key, 0.0) or 0.0)
        elapsed = current_time - last_press
        if elapsed < RSVP_COOLDOWN_SECONDS:
            remaining = int(RSVP_COOLDOWN_SECONDS - elapsed)
            return ("ERR_RSVP_COOLDOWN", {"guild_id": guild_id, "seconds": remaining})
        _rsvp_cooldowns[cd_key] = current_time

    ev_status = db_event.get("status")
    if ev_status == EventStatus.LOBBY_EXPIRED:
        return ("ERR_LOBBY_EXPIRED", {"guild_id": gid_chk})
    if (
        db_event.get("lobby_mode")
        and ev_status == EventStatus.ACTIVE
        and db_event.get("start_time") is None
    ):
        exp = db_event.get("lobby_expires_at")
        if exp is not None and current_time > float(exp):
            return ("ERR_LOBBY_EXPIRED", {"guild_id": gid_chk})
    if ev_status not in (EventStatus.ACTIVE, EventStatus.RESCHEDULED):
        return ("ERR_EV_INACTIVE", {})

    allowed_ids = parse_allowed_role_ids(db_event.get("rsvp_allowed_role_ids"))
    if allowed_ids:
        if not is_member:
            return ("ERR_RSVP_NEED_SERVER", {"guild_id": guild_id})
        if not any(rid in member_role_ids for rid in allowed_ids):
            return ("ERR_RSVP_ROLE_REQUIRED", {"guild_id": guild_id})

    return None


async def execute_rsvp_change(
    event_id: str,
    user_id: int,
    status: str,
    db_event: dict[str, Any],
    event_conf: dict[str, Any],
    active_set: dict[str, Any],
    guild_id: Any = None,
) -> RsvpTransitionResult:
    """Executes atomic RSVP reservation and determines promotion & role-sync requirements."""
    extra_dto = parse_extra_data(db_event.get("extra_data"))
    role_limits = dict(extra_dto.role_limits)
    opt = next((o for o in active_set.get("options", []) if o["id"] == status), None)
    if opt and opt.get("max_slots") and status not in role_limits:
        role_limits[status] = opt["max_slots"]

    positive_statuses = resolve_positive_statuses(active_set)
    max_acc = int(event_conf.get("max_accepted", 0) or 0)
    use_waitlist = bool(event_conf.get("use_waiting_list", True))
    wait_limit = int(extra_dto.waiting_list_limit or role_limits.get("waiting_list_limit", 0) or 0)

    result = await database.join_or_update_rsvp_atomic(
        event_id=event_id,
        user_id=user_id,
        status=status,
        positive_statuses=positive_statuses,
        max_accepted=max_acc,
        role_limits=role_limits,
        use_waiting_list=use_waitlist,
        waiting_list_limit=wait_limit,
    )

    if result.get("is_full"):
        err_type = result.get("error")
        if err_type == "waitlist_full":
            return RsvpTransitionResult(
                allowed=False,
                error_key="ERR_WAITLIST_FULL",
                error_kwargs={"guild_id": guild_id},
            )
        opt_name = (opt.get("label") or opt.get("id", status)) if opt else status
        return RsvpTransitionResult(
            allowed=False,
            error_key="ERR_POS_FULL",
            error_kwargs={"guild_id": guild_id, "name": opt_name},
        )

    target_status = result["target_status"]
    old_status = result["old_status"]
    was_positive = old_status in positive_statuses
    still_positive = target_status in positive_statuses
    should_promote = (was_positive and not still_positive) or (
        was_positive and still_positive and old_status != target_status
    )

    return RsvpTransitionResult(
        allowed=True,
        target_status=target_status,
        old_status=old_status,
        is_waitlist=bool(result.get("is_waitlist")),
        should_promote=should_promote,
        is_positive_now=still_positive,
        role_limits=role_limits,
        positive_statuses=positive_statuses,
        rsvps=result.get("rsvps"),
    )


async def execute_waitlist_promotion(
    event_id: str,
    event_conf: dict[str, Any],
    active_set: dict[str, Any],
    role_limits: dict[str, Any] | None = None,
) -> list[tuple[int, str]]:
    """Atomically promotes eligible waiting-list users and normalizes the returned list."""
    positive_statuses = resolve_positive_statuses(active_set)

    max_acc = int(event_conf.get("max_accepted", 0) or 0)
    merged_limits = merge_role_limits(active_set, role_limits)

    promoted_users = await database.promote_waiting_users_atomic(
        event_id=event_id,
        positive_statuses=positive_statuses,
        max_accepted=max_acc,
        role_limits=merged_limits,
    )

    normalized: list[tuple[int, str]] = []
    for promoted in promoted_users or []:
        if isinstance(promoted, (tuple, list)) and len(promoted) >= 2:
            normalized.append((int(promoted[0]), str(promoted[1])))
        elif isinstance(promoted, dict):
            normalized.append((int(promoted["user_id"]), str(promoted["target_role"])))
    return normalized

