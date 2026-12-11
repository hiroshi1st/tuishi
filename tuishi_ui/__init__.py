"""Textual UI components for the tuishi TUI multiplexer."""

from .banners import HOME_LOGO_MODES, TUISHI_ASCII_BANNER, render_home_banner
from .i18n import tr
from .themes import TEXT_STYLE_PRESETS, TUISHI_THEMES, register_all_themes
from .welcome import WelcomeScreen
from .widgets import (
    AppListItem,
    AppManagerView,
    AppSessionPane,
    ConfirmRemoveModal,
    ConfirmReqInstallModal,
    ConfirmResetModal,
    ConfirmScanModal,
    FocusTabBarRequested,
    GitHubTuisView,
    HelpView,
    HomeLauncherView,
    KeyCaptureModal,
    LogsView,
    MultiplexerTabBar,
    ReleaseAssetsModal,
    ScanView,
    SettingsView,
    TabDescriptor,
    TerminalPickerModal,
)

__all__ = [
    "AppListItem",
    "AppManagerView",
    "AppSessionPane",
    "ConfirmRemoveModal",
    "ConfirmReqInstallModal",
    "ConfirmResetModal",
    "ConfirmScanModal",
    "FocusTabBarRequested",
    "GitHubTuisView",
    "HelpView",
    "HomeLauncherView",
    "KeyCaptureModal",
    "LogsView",
    "MultiplexerTabBar",
    "ReleaseAssetsModal",
    "ScanView",
    "SettingsView",
    "TabDescriptor",
    "TerminalPickerModal",
    "TEXT_STYLE_PRESETS",
    "TUISHI_THEMES",
    "WelcomeScreen",
    "register_all_themes",
    "tr",
]
