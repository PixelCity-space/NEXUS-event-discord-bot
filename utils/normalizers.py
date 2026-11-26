"""Pure input normalization helpers for event fields."""

from __future__ import annotations

import re
from typing import Any


def normalize_rsvp_allowed_role_ids_value(raw: Any) -> str:
    """
    Comma-separated Discord role IDs (digits only per segment).
    Empty string = any member who can see the message may RSVP.
    """
    if raw is None:
        return ""
    s = str(raw).strip()
    if not s:
        return ""
    seen: set[str] = set()
    out: list[str] = []
    for part in s.split(","):
        digits = re.sub(r"\D", "", part.strip())
        if digits and digits not in seen:
            seen.add(digits)
            out.append(digits)
    return ",".join(out)


def normalize_image_urls_for_store(raw_images: Any) -> str | None:
    """Normalizes image URL input (str or list of str) into a comma-separated string for DB storage."""
    if not raw_images:
        return None
    if isinstance(raw_images, list):
        cleaned = [str(u).strip() for u in raw_images if str(u).strip()]
        return ",".join(cleaned) if cleaned else None
    s = str(raw_images).strip()
    return s if s else None

