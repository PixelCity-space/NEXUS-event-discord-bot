"""
Event Commands package for Nexus bot containing user, admin, draft, and system command groups.
"""

from .cogs import AdminCommands, DraftCommands, EventCommands, SystemCommands
from .helpers import handle_status_change
from .views import EventHistoryView, HelpView, MyEventsView, ReliabilityAuditView


async def setup(bot):
    """Extension entry point for Discord.py to load all event command cogs."""
    await bot.add_cog(EventCommands(bot))
    await bot.add_cog(AdminCommands(bot))
    await bot.add_cog(DraftCommands(bot))
    await bot.add_cog(SystemCommands(bot))

__all__ = [
    "setup",
    "EventCommands",
    "AdminCommands",
    "DraftCommands",
    "SystemCommands",
    "MyEventsView",
    "EventHistoryView",
    "ReliabilityAuditView",
    "HelpView",
    "handle_status_change",
]
