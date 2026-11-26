"""Repository for cross-table guild reporting and CSV export queries."""

from __future__ import annotations

from typing import Any

from ..connection import get_pool


async def get_guild_events_export(guild_id: int | str | None) -> list[Any]:
    """Fetches all events for a guild with aggregated stats for CSV export."""
    pool = await get_pool()
    return await pool.fetch(
        """
        SELECT 
            e.event_id, 
            e.title, 
            e.creator_id, 
            e.start_time, 
            e.status, 
            e.config_name,
            (SELECT COUNT(*) FROM rsvps r WHERE r.event_id = e.event_id) as total_rsvps,
            (SELECT COUNT(*) FROM rsvps r WHERE r.event_id = e.event_id AND r.attendance = 'no_show') as no_shows
        FROM active_events e
        WHERE e.guild_id = $1
        ORDER BY e.start_time DESC
        """,
        str(guild_id),
    )


async def get_guild_rsvps_export(guild_id: int | str | None) -> list[Any]:
    """Fetches all RSVP records for a guild joined with event titles."""
    pool = await get_pool()
    return await pool.fetch(
        """
        SELECT 
            e.title as event_title, 
            r.user_id, 
            r.status, 
            r.joined_at, 
            r.attendance
        FROM rsvps r
        JOIN active_events e ON r.event_id = e.event_id
        WHERE e.guild_id = $1
        ORDER BY e.start_time DESC, r.joined_at DESC
        """,
        str(guild_id),
    )

