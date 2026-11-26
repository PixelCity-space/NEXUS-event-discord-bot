from .base_view import BaseSetupView
from .cog import ServerSetupCog
from .config_schema import ServerSettings, SettingDefinition
from .modals import MultiReminderOffsetModal, SimpleConfigModal, ValidatedConfigModal
from .ui_builder import (
    create_color_dropdown,
    create_setting_modal_button,
    create_setting_select,
    create_setting_toggle_button,
)
from .views import (
    EventDefaultsView,
    GeneralSetupView,
    ReminderSetupView,
    ServerSetupView,
)


async def setup(bot):
    """Discord.py extension entry point."""
    await bot.add_cog(ServerSetupCog(bot))

__all__ = [
    "setup",
    "ServerSetupCog",
    "BaseSetupView",
    "ServerSettings",
    "SettingDefinition",
    "ValidatedConfigModal",
    "MultiReminderOffsetModal",
    "SimpleConfigModal",
    "create_setting_modal_button",
    "create_setting_toggle_button",
    "create_color_dropdown",
    "create_setting_select",
    "ServerSetupView",
    "GeneralSetupView",
    "ReminderSetupView",
    "EventDefaultsView",
]
