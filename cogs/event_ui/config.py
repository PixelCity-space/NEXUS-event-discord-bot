"""
Compatibility module re-exporting event and emoji set configurations from utils.templates.
"""

from utils.event_config import get_event_conf
from utils.templates import (
    CUSTOM_ICON_SETS,
    get_active_set,
    load_custom_sets,
)

__all__ = [
    "CUSTOM_ICON_SETS",
    "get_event_conf",
    "load_custom_sets",
    "get_active_set",
]
