"""Repository for event attendance tracking and participant reliability queries."""

from __future__ import annotations

import time
from typing import Any

from ..connection import get_pool


async def get_attendance_eligible_events(guild_id: int | str | None) -> list[Any]:
    """Fetches events from the last 7 days that have started."""
    pool = await get_pool()
    now = time.time()
    one_week_ago = now - (7 * 86400)
    return await pool.fetch(
        """
        SELECT event_id, title, start_time, status
        FROM active_events
        WHERE guild_id = $1 AND start_time < $2 AND start_time > $3
        ORDER BY start_time DESC
        """,
        str(guild_id),
        now,
        one_week_ago,
    )


async def get_event_attendance_data(event_id: str) -> list[Any]:
    """Fetches RSVPs and their current attendance status."""
    pool = await get_pool()
    return await pool.fetch(
        """
        SELECT user_id, status, attendance
        FROM rsvps
        WHERE event_id = $1
        ORDER BY status, user_id
        """,
        event_id,
    )


async def update_rsvp_attendance(event_id: str, user_id: int, status: str) -> None:
    """Updates the attendance column (present / no_show)."""
    pool = await get_pool()
    await pool.execute(
        """
        UPDATE rsvps
        SET attendance = $1
        WHERE event_id = $2 AND user_id = $3
        """,
        status,
        event_id,
        int(user_id),
    )


async def get_guild_reliability_stats(guild_id: int | str | None, all_time: bool = False) -> list[Any]:
    """Fetches user reliability and no-show stats for a guild."""
    pool = await get_pool()
    now = time.time()

    where_clause = "WHERE e.guild_id = $1"
    params: list[Any] = [str(guild_id)]

    if not all_time:
        where_clause += " AND e.start_time <= $2"
        params.append(now)

    query = f"""
        SELECT 
            r.user_id, 
            COUNT(*) as total_past_rsvps,
            SUM(CASE WHEN r.attendance = 'no_show' THEN 1 ELSE 0 END) as noshow_count
        FROM rsvps r
        JOIN active_events e ON r.event_id = e.event_id
        {where_clause}
        GROUP BY r.user_id
        HAVING SUM(CASE WHEN r.attendance = 'no_show' THEN 1 ELSE 0 END) > 0
        ORDER BY noshow_count DESC
    """
    return await pool.fetch(query, *params)


async def get_event_reliability_audit(event_id: str, guild_id: int | str | None) -> list[Any]:
    """Fetches reliability stats for all participants of a specific event."""
    pool = await get_pool()
    now = time.time()
    return await pool.fetch(
        """
        WITH participants AS (
            SELECT DISTINCT user_id FROM rsvps WHERE event_id = $1
        )
        SELECT 
            p.user_id, 
            COUNT(r2.event_id) as total_past_rsvps,
            SUM(CASE WHEN r2.attendance = 'no_show' THEN 1 ELSE 0 END) as noshow_count
        FROM participants p
        LEFT JOIN rsvps r2 ON p.user_id = r2.user_id
        LEFT JOIN active_events e ON r2.event_id = e.event_id AND e.guild_id = $2 AND e.start_time < $3
        GROUP BY p.user_id
        ORDER BY noshow_count DESC
        """,
        event_id,
        str(guild_id),
        now,
    )

