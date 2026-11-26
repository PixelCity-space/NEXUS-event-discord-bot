"""Repository for core RSVP CRUD and row-locked atomic RSVP persistence."""

import time
from typing import Any

from utils.rsvp_rules import evaluate_rsvp_assignment, evaluate_waitlist_promotions

from ..connection import get_pool


async def get_rsvps(event_id: str) -> list[Any]:
    """Fetches all RSVP records for an event (user_id, status)."""
    pool = await get_pool()
    return await pool.fetch("SELECT user_id, status FROM rsvps WHERE event_id = $1", event_id)


async def get_rsvps_batch(event_ids: list[str]) -> dict[str, list[dict[str, Any]]]:
    """Fetches RSVP records (user_id, status) for multiple events in a single batch query."""
    if not event_ids:
        return {}
    pool = await get_pool()
    rows = await pool.fetch(
        "SELECT event_id, user_id, status FROM rsvps WHERE event_id = ANY($1::text[])",
        event_ids,
    )
    grouped: dict[str, list[dict[str, Any]]] = {}
    for row in rows:
        eid = str(row["event_id"])
        grouped.setdefault(eid, []).append({"user_id": row["user_id"], "status": row["status"]})
    return grouped


async def update_rsvp(event_id: str, user_id: int, status: str) -> None:
    """Inserts or updates an RSVP status for a user, updating joined_at if the status changes."""
    now = time.time()
    pool = await get_pool()
    await pool.execute(
        """
        INSERT INTO rsvps (event_id, user_id, status, joined_at)
        VALUES ($1, $2, $3, $4)
        ON CONFLICT(event_id, user_id) DO UPDATE SET 
            status = EXCLUDED.status,
            joined_at = CASE WHEN rsvps.status != EXCLUDED.status THEN EXCLUDED.joined_at ELSE rsvps.joined_at END
        """,
        event_id,
        user_id,
        status,
        now,
    )


async def get_rsvps_with_time(event_id: str) -> list[Any]:
    """Fetches RSVPs ordered by join timestamp (FIFO queue)."""
    pool = await get_pool()
    return await pool.fetch(
        "SELECT user_id, status, joined_at FROM rsvps WHERE event_id = $1 ORDER BY joined_at ASC",
        event_id,
    )


async def promote_next_waiting(event_id: str, waiting_status: str, target_status: str) -> int | None:
    """Promotes the earliest queued user from waiting status to target status."""
    pool = await get_pool()
    row = await pool.fetchrow(
        """
        SELECT user_id FROM rsvps 
        WHERE event_id = $1 AND status = $2 
        ORDER BY joined_at ASC LIMIT 1
        """,
        event_id,
        waiting_status,
    )

    if row:
        user_id = int(dict(row)["user_id"])
        await pool.execute(
            "UPDATE rsvps SET status = $1 WHERE event_id = $2 AND user_id = $3",
            target_status,
            event_id,
            user_id,
        )
        return user_id
    return None


async def join_or_update_rsvp_atomic(
    event_id: str,
    user_id: int,
    status: str,
    positive_statuses: list[str],
    max_accepted: int = 0,
    role_limits: dict[str, int] | None = None,
    use_waiting_list: bool = True,
    waiting_list_limit: int = 0,
) -> dict[str, Any]:
    """
    Atomically joins or updates an RSVP for a user under a PostgreSQL row-level lock.
    Guarantees strict concurrency protection against overbooking and race conditions.
    """
    pool = await get_pool()
    now = time.time()

    async with pool.acquire() as conn, conn.transaction():
            await conn.execute(
                "SELECT event_id FROM active_events WHERE event_id = $1 FOR UPDATE",
                event_id,
            )
            rows = await conn.fetch(
                "SELECT user_id, status, joined_at FROM rsvps WHERE event_id = $1 ORDER BY joined_at ASC FOR UPDATE",
                event_id,
            )
            rsvps = [dict(r) for r in rows]

            decision = evaluate_rsvp_assignment(
                rsvps=rsvps,
                user_id=user_id,
                status=status,
                positive_statuses=positive_statuses,
                max_accepted=max_accepted,
                role_limits=role_limits,
                use_waiting_list=use_waiting_list,
                waiting_list_limit=waiting_list_limit,
            )
            if decision["is_full"]:
                return decision

            await conn.execute(
                """
                INSERT INTO rsvps (event_id, user_id, status, joined_at)
                VALUES ($1, $2, $3, $4)
                ON CONFLICT(event_id, user_id) DO UPDATE SET 
                    status = EXCLUDED.status,
                    joined_at = CASE WHEN rsvps.status != EXCLUDED.status THEN EXCLUDED.joined_at ELSE rsvps.joined_at END
                """,
                event_id,
                int(user_id),
                decision["target_status"],
                now,
            )
            uid_int = int(user_id)
            target_st = str(decision["target_status"])
            updated_rsvps: list[dict[str, Any]] = []
            found = False
            for r in rsvps:
                r_uid = int(r["user_id"])
                if r_uid == uid_int:
                    updated_rsvps.append({"user_id": r_uid, "status": target_st})
                    found = True
                else:
                    updated_rsvps.append({"user_id": r_uid, "status": str(r["status"])})
            if not found:
                updated_rsvps.append({"user_id": uid_int, "status": target_st})
            decision["rsvps"] = updated_rsvps
            return decision


async def promote_waiting_users_atomic(
    event_id: str,
    positive_statuses: list[str],
    max_accepted: int = 0,
    role_limits: dict[str, int] | None = None,
) -> list[tuple[int, str]]:
    """
    Atomically evaluates and promotes eligible waiting list users under a PostgreSQL row-level lock.
    Returns: list of (promoted_user_id, target_status) tuples.
    """
    pool = await get_pool()

    async with pool.acquire() as conn, conn.transaction():
            await conn.execute(
                "SELECT event_id FROM active_events WHERE event_id = $1 FOR UPDATE",
                event_id,
            )
            rows = await conn.fetch(
                "SELECT user_id, status, joined_at FROM rsvps WHERE event_id = $1 ORDER BY joined_at ASC FOR UPDATE",
                event_id,
            )
            rsvps = [dict(r) for r in rows]

            promoted = evaluate_waitlist_promotions(
                rsvps=rsvps,
                positive_statuses=positive_statuses,
                max_accepted=max_accepted,
                role_limits=role_limits,
            )
            for uid, target_status in promoted:
                await conn.execute(
                    "UPDATE rsvps SET status = $1 WHERE event_id = $2 AND user_id = $3",
                    target_status,
                    event_id,
                    uid,
                )

    return promoted
