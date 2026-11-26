import os
import sys

import pytest

# Ensure project root is in sys.path for test imports
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

from utils.cache import archive_hours_cache, guild_cache, stats_cache


@pytest.fixture(autouse=True)
def clear_shared_caches():
    """Ensures in-memory TTL caches do not leak state between tests."""
    guild_cache.clear_sync()
    stats_cache.clear_sync()
    archive_hours_cache.clear_sync()
    yield
    guild_cache.clear_sync()
    stats_cache.clear_sync()
    archive_hours_cache.clear_sync()
