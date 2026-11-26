-- Migration 003: Performance Indexes for Hot Scheduler, Series, and RSVP Queries

-- 1. Partial index for per-minute scheduler active/rescheduled event & reminder scans
CREATE INDEX IF NOT EXISTS idx_active_events_active_status
    ON active_events (status, start_time)
    WHERE status IN ('active', 'rescheduled');

-- 2. Composite index for series lookups and config existence checks
CREATE INDEX IF NOT EXISTS idx_active_events_guild_config
    ON active_events (guild_id, config_name);

-- 3. Composite index for FIFO waiting-list and ordered RSVP fetches
CREATE INDEX IF NOT EXISTS idx_rsvps_event_joined_at
    ON rsvps (event_id, joined_at);

-- 4. Partial index for reliability/no-show audit aggregations
CREATE INDEX IF NOT EXISTS idx_rsvps_noshow_user
    ON rsvps (user_id, event_id)
    WHERE attendance = 'no_show';

