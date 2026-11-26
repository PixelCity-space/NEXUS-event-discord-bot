"""Pure RSVP capacity, waitlist routing, and FIFO promotion evaluation rules."""

from __future__ import annotations

from typing import Any


def evaluate_rsvp_assignment(
    rsvps: list[dict[str, Any]],
    user_id: int,
    status: str,
    positive_statuses: list[str],
    max_accepted: int = 0,
    role_limits: dict[str, int] | None = None,
    use_waiting_list: bool = True,
    waiting_list_limit: int = 0,
) -> dict[str, Any]:
    """
    Evaluates the target RSVP status for a user given current event RSVPs and capacity rules.
    Pure function with no database or Discord dependencies.

    Returns dict with keys:
        - target_status: Optional[str]
        - old_status: Optional[str]
        - is_full: bool
        - is_waitlist: bool
        - error: Optional[str] ('position_full', 'waitlist_full', None)
    """
    limits = role_limits or {}
    uid = int(user_id)
    old_status = next((r["status"] for r in rsvps if int(r["user_id"]) == uid), None)

    target_status = status
    is_target_positive = status in positive_statuses
    role_limit = limits.get(status)

    other_role_count = sum(
        1 for r in rsvps if r["status"] == status and int(r["user_id"]) != uid
    )
    role_capped = role_limit is not None and other_role_count >= role_limit

    other_positive_count = sum(
        1 for r in rsvps if r["status"] in positive_statuses and int(r["user_id"]) != uid
    )
    event_capped = (
        is_target_positive and max_accepted > 0 and other_positive_count >= max_accepted
    )

    if role_capped or event_capped:
        if not use_waiting_list:
            return {
                "target_status": None,
                "old_status": old_status,
                "is_full": True,
                "is_waitlist": False,
                "error": "position_full",
            }

        waitlist_target = f"wait_{status}"
        if waiting_list_limit > 0:
            other_waitlist_count = sum(
                1
                for r in rsvps
                if str(r["status"]).startswith("wait_") and int(r["user_id"]) != uid
            )
            if other_waitlist_count >= waiting_list_limit and not str(old_status).startswith("wait_"):
                return {
                    "target_status": None,
                    "old_status": old_status,
                    "is_full": True,
                    "is_waitlist": False,
                    "error": "waitlist_full",
                }
        target_status = waitlist_target

    return {
        "target_status": target_status,
        "old_status": old_status,
        "is_full": False,
        "is_waitlist": str(target_status).startswith("wait_"),
        "error": None,
    }


def evaluate_waitlist_promotions(
    rsvps: list[dict[str, Any]],
    positive_statuses: list[str],
    max_accepted: int = 0,
    role_limits: dict[str, int] | None = None,
) -> list[tuple[int, str]]:
    """
    Evaluates FIFO-ordered waiting list entries against event and role capacity limits.
    Expects `rsvps` ordered by `joined_at ASC`. Pure function; returns list of (user_id, target_status).
    """
    limits = role_limits or {}
    working = [dict(r) for r in rsvps]
    waiting = [r for r in working if str(r["status"]).startswith("wait_")]
    if not waiting:
        return []

    promoted: list[tuple[int, str]] = []
    for entry in waiting:
        current_acc = sum(1 for r in working if r["status"] in positive_statuses)
        if max_accepted > 0 and current_acc >= max_accepted:
            break

        target_status = str(entry["status"]).replace("wait_", "", 1)
        role_limit = limits.get(target_status)
        if role_limit and sum(1 for r in working if r["status"] == target_status) >= role_limit:
            continue

        uid = int(entry["user_id"])
        entry["status"] = target_status
        promoted.append((uid, target_status))

    return promoted

