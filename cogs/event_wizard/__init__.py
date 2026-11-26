from .helpers import resolve_channel
from .modals import (
    AdvancedSettingsModal,
    ColorModal,
    CreatorModal,
    NotificationSettingsModal,
    ReminderMessagesModal,
    ReminderOffsetModal,
    RoleLimitsModal,
    RsvpRolesModal,
    SingleEventModal,
    SingleEventSupplementaryModal,
    Step1Modal,
    Step2Modal,
    Step3Modal,
)
from .state import WizardState
from .views import EventWizardView, WizardStartView


async def setup(bot):
    """Discord.py extension entry point."""

__all__ = [
    "setup",
    "resolve_channel",
    "WizardState",
    "WizardStartView",
    "EventWizardView",
    "SingleEventModal",
    "Step1Modal",
    "SingleEventSupplementaryModal",
    "Step2Modal",
    "Step3Modal",
    "AdvancedSettingsModal",
    "RoleLimitsModal",
    "RsvpRolesModal",
    "NotificationSettingsModal",
    "ReminderMessagesModal",
    "ReminderOffsetModal",
    "CreatorModal",
    "ColorModal",
]
