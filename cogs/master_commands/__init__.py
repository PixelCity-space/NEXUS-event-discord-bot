"""
Master Commands package for Nexus bot containing owner-only hub and bot maintenance commands.
"""

from .cog import MasterCommands
from .modals import PresenceConfigModal, StatusModal
from .views import MasterPresenceView, PresenceEditView


async def setup(bot):
    """Extension entry point for Discord.py."""
    await bot.add_cog(MasterCommands(bot))

__all__ = [
    "setup",
    "MasterCommands",
    "MasterPresenceView",
    "PresenceEditView",
    "PresenceConfigModal",
    "StatusModal",
]
