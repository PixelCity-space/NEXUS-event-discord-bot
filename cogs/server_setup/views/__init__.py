from .event_defaults import EventDefaultsView
from .general import GeneralSetupView
from .main_menu import ServerSetupView
from .registry import get_view, register_view
from .reminders import ReminderSetupView

__all__ = [
    "register_view",
    "get_view",
    "ServerSetupView",
    "GeneralSetupView",
    "ReminderSetupView",
    "EventDefaultsView",
]
