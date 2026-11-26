"""Event configuration lookup from config.jsonc."""

from __future__ import annotations

from utils.config import config
from utils.logger import log


def get_event_conf(name: str) -> dict | None:
    """Retrieves merged configuration settings for a given event name or config_name."""
    try:
        events = config.get("events_config", [])
        defaults = config.get("globals", {}).get("event_defaults", {})

        for e in events:
            if e.get("config_name") == name or e.get("name") == name:
                merged = defaults.copy()
                merged.update(e)
                return merged
    except Exception as e:
        log.error("Error loading event config: %s", e)
    return None

