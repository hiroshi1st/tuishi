"""Main entry point for the tuishi cross-platform TUI multiplexer."""

from __future__ import annotations

import os
import shutil
from pathlib import Path

from textual import on
from textual.app import App, ComposeResult
from textual.binding import Binding, BindingsMap
from textual.containers import Vertical
from textual.widget import Widget
from textual.widgets import Footer

from tuishi_core import (
    DEFAULT_KEYBINDINGS,
    ROOT_DIR,
    AppEntry,
    ShellOption,
    detect_os,
    discover_all_apps,
    discover_available_shells,
    ensure_directories,
    load_settings,
    reset_all_app_configs,
    save_settings,
    snapshot_factory_defaults,
)
from tuishi_ui import (
    HOME_LOGO_MODES,
    AppManagerView,
    AppSessionPane,
    ConfirmResetModal,
    FocusTabBarRequested,
    GitHubTuisView,
    HelpView,
    HomeLauncherView,
    LogsView,
    MultiplexerTabBar,
    ScanView,
    SettingsView,
    TabDescriptor,
    TerminalPickerModal,
    WelcomeScreen,
    register_all_themes,
    tr,
)
from tuishi_ui.themes import TEXT_STYLE_CLASSES, TEXT_STYLE_PRESETS, TUISHI_THEMES


class TuishiApp(App):
    """Cross-platform TUI multiplexer, app launcher, and AI workspace."""

    TITLE = "tuishi"
    SUB_TITLE = "TUI Multiplexer"

    CSS = """
    Screen {
        layout: vertical;
        background: $background;
    }

    #tab-content-host {
        height: 1fr;
        background: transparent;
    }

    Footer {
        height: 1;
    }
    Footer.-compact FooterKey {
        margin-right: 1 !important;
    }
    Footer.-compact FooterKey .footer-key--key {
        padding: 0 !important;
    }
    Footer.-compact FooterKey .footer-key--description {
        padding: 0 0 0 1 !important;
    }

    /* --- Live Font / Text Style Presets ----------------------------------- */
    Screen.style-modern-clean .col-header,
    Screen.style-modern-clean #home-banner-text {
        text-style: bold;
    }

    Screen.style-bold-terminal * {
        text-style: bold;
    }
    Screen.style-bold-terminal #col-left,
    Screen.style-bold-terminal #col-tuishi-apps {
        border-right: heavy $foreground 35%;
    }
    Screen.style-bold-terminal #session-log,
    Screen.style-bold-terminal #session-vt,
    Screen.style-bold-terminal #global-richlog {
        border: heavy $foreground 35%;
    }

    Screen.style-minimal-italic .home-nav-btn,
    Screen.style-minimal-italic #home-os-footer,
    Screen.style-minimal-italic .settings-hint {
        text-style: italic;
    }
    Screen.style-minimal-italic #session-log,
    Screen.style-minimal-italic #session-vt,
    Screen.style-minimal-italic #global-richlog {
        border: none;
    }

    Screen.style-compact-mono #col-left {
        width: 26;
        padding: 0 1;
    }
    Screen.style-compact-mono .home-app-col {
        padding: 0 1;
    }
    Screen.style-compact-mono #session-log,
    Screen.style-compact-mono #session-vt,
    Screen.style-compact-mono #global-richlog {
        border: ascii $foreground 35%;
    }

    Screen.style-high-contrast {
        background: #000000;
    }
    Screen.style-high-contrast .home-app-list > ListItem {
        color: #ffffff;
    }
    Screen.style-high-contrast #session-log,
    Screen.style-high-contrast #session-vt,
    Screen.style-high-contrast #global-richlog {
        border: double #ffffff 80%;
    }
    """

    BINDINGS = [
        Binding("ctrl+t", "new_tab", "New", show=True),
        Binding("ctrl+w", "close_active_tab", "Close", show=True),
        Binding("alt+right", "next_tab", "Next Tab", show=False),
        Binding("alt+left", "prev_tab", "Prev Tab", show=False),
        Binding("f2", "open_settings_tab", "Settings", show=True),
        Binding("f4", "toggle_raw_keys", "Raw", show=True),
        Binding("f5", "refresh_apps", "Refresh", show=True),
        Binding("f6", "fullscreen_active_tab", "Full", show=True),
        Binding("ctrl+q", "quit", "Quit", show=True),
    ]

    def __init__(self) -> None:
        super().__init__()
        ensure_directories()
        snapshot_factory_defaults()
        self._os_name = detect_os()
        self._settings = load_settings()
        self._lang = str(self._settings.get("language", "en"))
        if self._lang not in ("tr", "en"):
            self._lang = "en"
        self._rebuild_bindings(self._lang)
        self._tuishi_apps: list[AppEntry] = []
        self._os_apps: list[AppEntry] = []

        self._tab_counter = 0
        self._tab_order: list[str] = []
        self._tab_meta: dict[str, TabDescriptor] = {}
        self._tab_panes: dict[str, Widget] = {}
        self._active_tab_id: str = ""
        self._logs_buffer: list[tuple[str, str]] = []
        self._in_app_fullscreen: bool = False
        self._pending_terminal_clear: bool = False

    def _display(self, screen, renderable) -> None:
        """Optionally prepend OSC 8 reset + Erase Display inside the same synchronized frame."""
        if (
            self._pending_terminal_clear
            and renderable is not None
            and not self._batch_count
            and self._running
            and not self._closed
            and not self.is_headless
            and self._driver is not None
        ):
            self._pending_terminal_clear = False
            orig_write = self._driver.write
            sent = False

            def _prepend_clear(chunk: str) -> None:
                nonlocal sent
                if not sent:
                    sent = True
                    # Reset any active/stale Windows Terminal OSC 8 hyperlink and erase viewport before full repaint.
                    if chunk.startswith("\x1b[?2026h"):
                        orig_write(chunk + "\x1b]8;;\x1b\\\x1b[2J")
                        return
                    orig_write("\x1b]8;;\x1b\\\x1b[2J")
                orig_write(chunk)

            self._driver.write = _prepend_clear
            try:
                super()._display(screen, renderable)
            finally:
                self._driver.write = orig_write
            return
        super()._display(screen, renderable)

    def _rebuild_bindings(self, lang: str) -> None:
        kb = dict(DEFAULT_KEYBINDINGS)
        saved_kb = self._settings.get("keybindings")
        if isinstance(saved_kb, dict):
            for k, v in saved_kb.items():
                if k in kb and isinstance(v, str) and v.strip():
                    kb[k] = v.strip().lower()
        self._settings["keybindings"] = kb
        base_bindings = [
            Binding(kb["quit"], "quit", tr(lang, "bind_quit"), show=True, priority=True),
            Binding(kb["new_tab"], "new_tab", tr(lang, "bind_new_tab"), show=True, priority=True),
            Binding(kb["close_tab"], "close_active_tab", tr(lang, "bind_close_tab"), show=True, priority=True),
            Binding(kb["next_tab"], "next_tab", tr(lang, "bind_next_tab"), show=False, priority=True),
            Binding(kb["prev_tab"], "prev_tab", tr(lang, "bind_prev_tab"), show=False, priority=True),
            Binding(kb["open_settings"], "open_settings_tab", tr(lang, "bind_settings"), show=True),
            Binding(kb["toggle_process"], "toggle_process_active_tab", tr(lang, "bind_toggle_proc"), show=True, priority=True),
            Binding(kb["toggle_raw"], "toggle_raw_keys", tr(lang, "bind_raw"), show=True),
            Binding(kb["refresh_apps"], "refresh_apps", tr(lang, "bind_refresh"), show=True),
            Binding(kb["fullscreen"], "fullscreen_active_tab", tr(lang, "bind_fullscreen"), show=True, priority=True),
            Binding("f11", "fullscreen_active_tab", tr(lang, "bind_fullscreen"), show=False, priority=True),
            Binding(kb["native_console"], "native_console_active_tab", tr(lang, "bind_native"), show=True, priority=True),
        ]
        self._bindings = BindingsMap(base_bindings)

    def get_key_display(self, binding: Binding) -> str:
        """Display literal shortcut names (e.g. ctrl+q instead of ^q) in Footer."""
        return binding.key_display or binding.key

    def compose(self) -> ComposeResult:
        yield MultiplexerTabBar(os_name=self._os_name, lang=self._lang)
        yield Vertical(id="tab-content-host")
        yield Footer(compact=True)

    def on_mount(self) -> None:
        register_all_themes(self)
        self._apply_theme(self._settings.get("theme", "tuishi-private"), persist=False)
        self._apply_text_style(self._settings.get("text_style", "modern-clean"), persist=False)
        self.refresh_bindings()

        self._tuishi_apps, self._os_apps = discover_all_apps(self._os_name)
        self._log_global(
            f"tuishi started · os: {self._os_name} · "
            f"tuishi-apps: {len(self._tuishi_apps)} · external: {len(self._os_apps)}",
            "cyan",
        )

        home_id = self._create_home_tab(title=tr(self._lang, "tab_home"), closable=False)
        self._activate_tab(home_id)

        if self._settings.get("show_welcome", True):
            self.push_screen(WelcomeScreen(), callback=self._on_welcome_closed)
        else:
            self.call_after_refresh(self._focus_active_pane)

    def _on_welcome_closed(self, _result: None = None) -> None:
        self.call_after_refresh(self._focus_active_pane)

    def _focus_active_pane(self) -> None:
        active = self._tab_panes.get(self._active_tab_id)
        focus_fn = getattr(active, "focus_default", None)
        if callable(focus_fn):
            focus_fn()

    def on_unmount(self) -> None:
        for pane in self._tab_panes.values():
            if isinstance(pane, AppSessionPane):
                pane.stop_process(quiet=True)

    # --- Theme, Style & Language ---------------------------------------------

    def _apply_theme(self, theme_id: str, persist: bool = True) -> None:
        if theme_id not in TUISHI_THEMES:
            theme_id = "tuishi-private"
        self.theme = theme_id
        self._settings["theme"] = theme_id
        if persist:
            save_settings(self._settings)

    def _apply_text_style(self, style_id: str, persist: bool = True) -> None:
        if style_id not in TEXT_STYLE_PRESETS:
            style_id = "modern-clean"
        for cls in TEXT_STYLE_CLASSES:
            self.screen.remove_class(cls)
        self.screen.add_class(f"style-{style_id}")
        self.screen.refresh(layout=True)
        self._settings["text_style"] = style_id
        if persist:
            save_settings(self._settings)

    def _apply_home_logo(self, logo_id: str, persist: bool = True) -> None:
        if logo_id not in HOME_LOGO_MODES:
            logo_id = "tuishi-anim"
        self._settings["home_logo"] = logo_id
        if persist:
            save_settings(self._settings)
        for pane in self._tab_panes.values():
            if isinstance(pane, HomeLauncherView):
                pane.set_logo_mode(logo_id)

    def _apply_language(self, lang: str, persist: bool = True) -> None:
        if lang not in ("tr", "en"):
            lang = "en"
        self._lang = lang
        self._settings["language"] = lang
        if persist:
            save_settings(self._settings)

        self._rebuild_bindings(lang)
        self.refresh_bindings()
        self.query_one(MultiplexerTabBar).set_language(lang)

        home_idx = 0
        for tid in self._tab_order:
            meta = self._tab_meta.get(tid)
            if meta is None:
                continue
            if meta.kind == "home":
                home_idx += 1
                base = tr(lang, "tab_home")
                meta.title = base if home_idx == 1 else f"{base} {home_idx}"
            elif meta.kind == "ayarlar":
                meta.title = tr(lang, "tab_settings")
            elif meta.kind == "logs":
                meta.title = tr(lang, "tab_logs")
            elif meta.kind == "help":
                meta.title = tr(lang, "tab_help")
            elif meta.kind == "scan":
                meta.title = tr(lang, "tab_scan")
            elif meta.kind == "manage":
                meta.title = tr(lang, "tab_manage")
            elif meta.kind == "github":
                meta.title = tr(lang, "tab_github")
        self._sync_tab_bar()

        for pane in self._tab_panes.values():
            setter = getattr(pane, "set_language", None)
            if callable(setter):
                setter(lang)

    # --- Global Log Helper ---------------------------------------------------

    def _log_global(self, message: str, style: str = "white") -> None:
        self._logs_buffer.append((message, style))
        for pane in self._tab_panes.values():
            if isinstance(pane, LogsView):
                pane.append_log(message, style)

    # --- Multiplexer Tab Management ------------------------------------------

    def _next_tab_id(self, prefix: str) -> str:
        self._tab_counter += 1
        return f"{prefix}-{self._tab_counter}"

    def _sync_tab_bar(self) -> None:
        tabs = [self._tab_meta[tid] for tid in self._tab_order if tid in self._tab_meta]
        self.query_one(MultiplexerTabBar).sync_tabs(tabs, self._active_tab_id)

    def _mount_tab(
        self,
        tab_id: str,
        title: str,
        pane: Widget,
        *,
        closable: bool = True,
        kind: str = "app",
        activate: bool = False,
    ) -> str:
        host = self.query_one("#tab-content-host", Vertical)
        pane.display = activate
        host.mount(pane)
        self._tab_order.append(tab_id)
        self._tab_meta[tab_id] = TabDescriptor(
            tab_id=tab_id,
            title=title,
            closable=closable,
            kind=kind,
        )
        self._tab_panes[tab_id] = pane
        if activate:
            self._active_tab_id = tab_id
            for tid, p in self._tab_panes.items():
                p.display = tid == tab_id
        self._sync_tab_bar()
        return tab_id

    def _set_in_app_fullscreen(self, enabled: bool) -> None:
        self._in_app_fullscreen = enabled
        self.query_one(MultiplexerTabBar).display = not enabled
        self.query_one(Footer).display = not enabled
        for pane in self._tab_panes.values():
            if isinstance(pane, (AppSessionPane, ScanView, GitHubTuisView)):
                pane.set_fullscreen_chrome(enabled and pane.tab_id == self._active_tab_id if isinstance(pane, AppSessionPane) else enabled and self._tab_panes.get(self._active_tab_id) is pane)
        if enabled:
            self.notify(tr(self._lang, "toast_fullscreen_on"), timeout=2.5)

    def _activate_tab(self, tab_id: str) -> None:
        if tab_id not in self._tab_panes:
            return
        prev_id = self._active_tab_id
        prev_pane = self._tab_panes.get(prev_id)
        if self._in_app_fullscreen and tab_id != prev_id:
            self._set_in_app_fullscreen(False)
        self._active_tab_id = tab_id
        for tid, pane in self._tab_panes.items():
            pane.display = tid == tab_id
        self._sync_tab_bar()
        if prev_id != tab_id and (
            self._pending_terminal_clear
            or isinstance(prev_pane, (GitHubTuisView, ScanView, AppSessionPane))
        ):
            self._pending_terminal_clear = True
            self.screen.refresh()
        active_pane = self._tab_panes.get(tab_id)
        if isinstance(active_pane, SettingsView):
            active_pane.refresh_disk_usage()
        self.call_after_refresh(self._focus_active_pane)

    def _close_tab(self, tab_id: str) -> None:
        meta = self._tab_meta.get(tab_id)
        if meta is None or not meta.closable:
            return
        pane = self._tab_panes.pop(tab_id, None)
        if isinstance(pane, AppSessionPane):
            pane.stop_process()
        if isinstance(pane, (GitHubTuisView, ScanView, AppSessionPane)):
            self._pending_terminal_clear = True
        if pane is not None:
            pane.remove()
        self._tab_meta.pop(tab_id, None)
        idx = self._tab_order.index(tab_id) if tab_id in self._tab_order else 0
        if tab_id in self._tab_order:
            self._tab_order.remove(tab_id)

        if self._active_tab_id == tab_id and self._tab_order:
            new_idx = max(0, min(idx - 1, len(self._tab_order) - 1))
            self._activate_tab(self._tab_order[new_idx])
        else:
            self._sync_tab_bar()
            if self._pending_terminal_clear:
                self.screen.refresh()

    def _create_home_tab(self, title: str | None = None, closable: bool = True) -> str:
        tab_id = self._next_tab_id("home")
        home_count = sum(1 for p in self._tab_panes.values() if isinstance(p, HomeLauncherView)) + 1
        base = tr(self._lang, "tab_home")
        tab_title = title or (f"{base} {home_count}" if home_count > 1 else base)
        view = HomeLauncherView(
            self._os_name,
            lang=self._lang,
            logo_mode=self._settings.get("home_logo", "tuishi-anim"),
        )
        view.set_apps(self._tuishi_apps, self._os_apps)
        self._mount_tab(tab_id, tab_title, view, closable=closable, kind="home", activate=True)
        return tab_id

    def _open_singleton_tab(self, kind: str) -> str:
        target_cls = {
            "ayarlar": SettingsView,
            "logs": LogsView,
            "help": HelpView,
            "scan": ScanView,
            "manage": AppManagerView,
            "github": GitHubTuisView,
        }[kind]
        for tid in self._tab_order:
            if isinstance(self._tab_panes.get(tid), target_cls):
                self._activate_tab(tid)
                return tid

        title_key = {
            "ayarlar": "tab_settings",
            "logs": "tab_logs",
            "help": "tab_help",
            "scan": "tab_scan",
            "manage": "tab_manage",
            "github": "tab_github",
        }[kind]
        title = tr(self._lang, title_key)
        tab_id = self._next_tab_id(kind)
        if kind == "ayarlar":
            pane: Widget = SettingsView(self._settings)
        elif kind == "logs":
            logs_view = LogsView(lang=self._lang)
            for msg, style in self._logs_buffer:
                logs_view.append_log(msg, style)
            pane = logs_view
        elif kind == "scan":
            pane = ScanView(
                self._tuishi_apps,
                self._os_apps,
                lang=self._lang,
                on_global_log=self._log_global,
                keybindings=self._settings.get("keybindings"),
            )
        elif kind == "github":
            pane = GitHubTuisView(
                lang=self._lang,
                on_global_log=self._log_global,
                keybindings=self._settings.get("keybindings"),
                curated_lists=self._settings.get("github_curated_lists"),
            )
        elif kind == "manage":
            pane = AppManagerView(self._tuishi_apps, self._os_apps, lang=self._lang)
        else:
            pane = HelpView(lang=self._lang)

        self._mount_tab(tab_id, title, pane, closable=True, kind=kind, activate=True)
        self.call_after_refresh(self._focus_active_pane)
        return tab_id

    def _launch_app_in_tab(self, app_entry: AppEntry) -> None:
        tab_id = self._next_tab_id("app")
        default_mode = self._settings.get("default_launch_mode", "embedded")
        mode = "fullscreen" if default_mode == "fullscreen" else "embedded"
        pane = AppSessionPane(
            tab_id=tab_id,
            app_entry=app_entry,
            on_global_log=self._log_global,
            auto_start=mode,
            lang=self._lang,
            keybindings=self._settings.get("keybindings"),
        )
        self._mount_tab(tab_id, app_entry.name, pane, closable=True, kind="app", activate=True)

    # --- Event Handlers ------------------------------------------------------

    @on(FocusTabBarRequested)
    def _on_focus_tab_bar(self) -> None:
        self.query_one(MultiplexerTabBar).focus_active_tab()

    @on(MultiplexerTabBar.TabBarExitDown)
    def _on_tab_bar_exit_down(self) -> None:
        self._focus_active_pane()

    @on(MultiplexerTabBar.TabActivated)
    def _on_tab_activated(self, event: MultiplexerTabBar.TabActivated) -> None:
        self._activate_tab(event.tab_id)

    @on(MultiplexerTabBar.NewTabRequested)
    def _on_new_tab_requested(self) -> None:
        self.action_new_tab()

    @on(MultiplexerTabBar.CloseTabRequested)
    def _on_close_tab_requested(self, event: MultiplexerTabBar.CloseTabRequested) -> None:
        self._close_tab(event.tab_id)

    @on(HomeLauncherView.OpenTerminalRequested)
    def _on_open_terminal(self) -> None:
        self._open_terminal_tab()

    @on(HomeLauncherView.OpenScanRequested)
    def _on_open_scan(self) -> None:
        self._open_singleton_tab("scan")

    @on(HomeLauncherView.OpenManageRequested)
    def _on_open_manage(self) -> None:
        self._open_singleton_tab("manage")

    @on(HomeLauncherView.OpenGitHubRequested)
    def _on_open_github(self) -> None:
        self._open_singleton_tab("github")

    @on(GitHubTuisView.AppsInstalled)
    @on(ScanView.RequirementsInstalled)
    def _on_github_app_installed(self) -> None:
        self.action_refresh_apps()

    @on(GitHubTuisView.CuratedListsUpdated)
    def _on_curated_lists_updated(self, event: GitHubTuisView.CuratedListsUpdated) -> None:
        self._settings["github_curated_lists"] = list(event.lists)
        save_settings(self._settings)
        self._log_global(f"curated GitHub lists updated: {', '.join(event.lists)}", "cyan")

    @on(AppManagerView.AppsChanged)
    def _on_apps_changed(self, event: AppManagerView.AppsChanged) -> None:
        if event.removed_app_id:
            for tid in list(self._tab_order):
                pane = self._tab_panes.get(tid)
                if isinstance(pane, AppSessionPane) and pane.app_entry.id == event.removed_app_id:
                    self._close_tab(tid)
            return
        self.action_refresh_apps()
        if event.open_scan:
            self._open_singleton_tab("scan")
            for pane in self._tab_panes.values():
                if isinstance(pane, ScanView):
                    pane.set_apps(self._tuishi_apps, self._os_apps)
                    break

    @on(HomeLauncherView.OpenSectionRequested)
    def _on_open_section(self, event: HomeLauncherView.OpenSectionRequested) -> None:
        self._open_singleton_tab(event.section)

    @on(HomeLauncherView.LaunchAppRequested)
    def _on_launch_app(self, event: HomeLauncherView.LaunchAppRequested) -> None:
        self._launch_app_in_tab(event.app_entry)

    @on(AppSessionPane.StateChanged)
    def _on_session_state(self, event: AppSessionPane.StateChanged) -> None:
        meta = self._tab_meta.get(event.tab_id)
        if meta is not None:
            meta.running = event.running
            self._sync_tab_bar()

    @on(AppSessionPane.CloseRequested)
    def _on_session_close(self, event: AppSessionPane.CloseRequested) -> None:
        if self._in_app_fullscreen:
            self._set_in_app_fullscreen(False)
        self._close_tab(event.tab_id)

    @on(AppSessionPane.ToggleFullscreenRequested)
    @on(ScanView.ToggleFullscreenRequested)
    @on(GitHubTuisView.ToggleFullscreenRequested)
    def _on_toggle_fullscreen(self) -> None:
        self.action_fullscreen_active_tab()

    @on(AppSessionPane.LaunchNativeConsoleRequested)
    def _on_launch_native_console(self) -> None:
        self.action_native_console_active_tab()

    @on(SettingsView.LanguageChanged)
    def _on_language_changed(self, event: SettingsView.LanguageChanged) -> None:
        self._apply_language(event.lang, persist=True)
        self._log_global(f"language changed: {event.lang}", "dim")

    @on(SettingsView.ThemeChanged)
    def _on_theme_changed(self, event: SettingsView.ThemeChanged) -> None:
        self._apply_theme(event.theme_id, persist=True)
        self._log_global(f"theme changed: {event.theme_id}", "dim")

    @on(SettingsView.TextStyleChanged)
    def _on_text_style_changed(self, event: SettingsView.TextStyleChanged) -> None:
        self._apply_text_style(event.style_id, persist=True)
        self._log_global(f"text style changed: {event.style_id}", "dim")

    @on(SettingsView.HomeLogoChanged)
    def _on_home_logo_changed(self, event: SettingsView.HomeLogoChanged) -> None:
        self._apply_home_logo(event.logo_id, persist=True)
        self._log_global(f"home logo changed: {event.logo_id}", "dim")

    @on(SettingsView.OsOverrideChanged)
    def _on_os_override_changed(self, event: SettingsView.OsOverrideChanged) -> None:
        self._settings["os_override"] = event.os_override
        save_settings(self._settings)
        self._os_name = detect_os()
        self.query_one(MultiplexerTabBar).set_os_name(self._os_name)
        for pane in self._tab_panes.values():
            if isinstance(pane, GitHubTuisView):
                pane.set_target_os(self._os_name)
        self.action_refresh_apps()
        self._log_global(f"active OS target changed: {self._os_name} (mode={event.os_override})", "cyan")

    @on(SettingsView.PreferenceChanged)
    def _on_preference_changed(self, event: SettingsView.PreferenceChanged) -> None:
        self._settings[event.key] = event.value
        save_settings(self._settings)

    def _sync_child_keybindings(self) -> None:
        kb = self._settings.get("keybindings", DEFAULT_KEYBINDINGS)
        for pane in self._tab_panes.values():
            updater = getattr(pane, "update_keybindings", None)
            if callable(updater):
                updater(kb)

    @on(SettingsView.KeybindingChanged)
    def _on_keybinding_changed(self, event: SettingsView.KeybindingChanged) -> None:
        kb = dict(DEFAULT_KEYBINDINGS)
        kb.update(self._settings.get("keybindings") or {})
        kb[event.action] = event.key
        self._settings["keybindings"] = kb
        save_settings(self._settings)
        self._rebuild_bindings(self._lang)
        self.refresh_bindings()
        self._sync_child_keybindings()
        self._log_global(f"shortcut updated: {event.action} -> {event.key}", "dim")

    @on(SettingsView.ResetKeybindingsRequested)
    def _on_reset_keybindings(self) -> None:
        self._settings["keybindings"] = dict(DEFAULT_KEYBINDINGS)
        save_settings(self._settings)
        self._rebuild_bindings(self._lang)
        self.refresh_bindings()
        self._sync_child_keybindings()
        self._log_global("shortcuts reset to defaults", "dim")

    @on(SettingsView.ResetTuishiDefaultsRequested)
    def _on_reset_tuishi_defaults(self) -> None:
        preserved_lists = list(self._settings.get("github_curated_lists", []))
        self._settings = {
            "theme": "tuishi-private",
            "text_style": "modern-clean",
            "home_logo": "tuishi-anim",
            "language": "en",
            "show_welcome": True,
            "default_launch_mode": "embedded",
            "keybindings": dict(DEFAULT_KEYBINDINGS),
            "os_override": "auto",
        }
        if preserved_lists:
            self._settings["github_curated_lists"] = preserved_lists
        save_settings(self._settings)
        self._apply_theme("tuishi-private", persist=False)
        self._apply_text_style("modern-clean", persist=False)
        self._apply_home_logo("tuishi-anim", persist=False)
        self._apply_language("en", persist=False)
        self._os_name = detect_os()
        self.query_one(MultiplexerTabBar).set_os_name(self._os_name)
        for pane in self._tab_panes.values():
            if isinstance(pane, GitHubTuisView):
                pane.set_target_os(self._os_name)
            elif isinstance(pane, SettingsView):
                pane.apply_settings_state(self._settings)
        self.action_refresh_apps()
        self._log_global("tuishi settings reset to defaults (en, tuishi-private, tuishi-anim)", "cyan")

    @on(SettingsView.ResetConfigsRequested)
    def _on_reset_requested(self) -> None:
        def handle_confirm(confirmed: bool | None) -> None:
            if not confirmed:
                return
            for pane in self._tab_panes.values():
                if isinstance(pane, AppSessionPane):
                    pane.stop_process()
            report = reset_all_app_configs()
            for pane in self._tab_panes.values():
                if isinstance(pane, SettingsView):
                    pane.show_reset_report(report)
            self._log_global(
                f"Config Reset: {report.apps_scanned} apps scanned, "
                f"{report.dirs_cleaned} dirs cleaned, {report.files_restored} files restored.",
                "green",
            )

        self.push_screen(ConfirmResetModal(lang=self._lang), callback=handle_confirm)

    # --- Actions -------------------------------------------------------------

    def action_new_tab(self) -> None:
        self._create_home_tab(closable=True)
        self.call_after_refresh(self._focus_active_pane)

    def action_close_active_tab(self) -> None:
        self._close_tab(self._active_tab_id)

    def action_next_tab(self) -> None:
        if len(self._tab_order) < 2 or self._active_tab_id not in self._tab_order:
            return
        idx = (self._tab_order.index(self._active_tab_id) + 1) % len(self._tab_order)
        self._activate_tab(self._tab_order[idx])

    def action_prev_tab(self) -> None:
        if len(self._tab_order) < 2 or self._active_tab_id not in self._tab_order:
            return
        idx = (self._tab_order.index(self._active_tab_id) - 1) % len(self._tab_order)
        self._activate_tab(self._tab_order[idx])

    def _launch_shell_in_tab(self, shell: ShellOption) -> None:
        tab_title = shell.id or tr(self._lang, "tab_terminal")
        term_entry = AppEntry(
            id=f"tuishi:terminal:{self._tab_counter + 1}",
            name=tab_title,
            folder_name="terminal",
            source="tuishi",
            os_name=self._os_name,
            directory=Path.home(),
            executable=shell.executable,
            command=list(shell.command),
            kind="shell",
            description=f"Interactive terminal session ({shell.name})",
        )
        tab_id = self._next_tab_id("term")
        pane = AppSessionPane(
            tab_id=tab_id,
            app_entry=term_entry,
            on_global_log=self._log_global,
            auto_start="embedded",
            lang=self._lang,
            keybindings=self._settings.get("keybindings"),
        )
        self._mount_tab(tab_id, tab_title, pane, closable=True, kind="app", activate=True)

    def _open_terminal_tab(self) -> None:
        shells = discover_available_shells()
        if not shells:
            fallback_exe = Path(os.environ.get("COMSPEC", "cmd.exe") if os.name == "nt" else os.environ.get("SHELL", "/bin/sh"))
            self._launch_shell_in_tab(
                ShellOption(
                    id="terminal",
                    name=tr(self._lang, "tab_terminal"),
                    executable=fallback_exe,
                    command=[str(fallback_exe)],
                    detail=str(fallback_exe),
                )
            )
            return
        if len(shells) == 1:
            self._launch_shell_in_tab(shells[0])
            return

        def _on_picked(picked: ShellOption | None) -> None:
            if picked is not None:
                self._launch_shell_in_tab(picked)

        self.push_screen(TerminalPickerModal(shells, lang=self._lang), callback=_on_picked)

    def action_open_settings_tab(self) -> None:
        self._open_singleton_tab("ayarlar")

    def action_toggle_process_active_tab(self) -> None:
        active = self._tab_panes.get(self._active_tab_id)
        if isinstance(active, AppSessionPane):
            if active.is_running:
                active.stop_process()
            else:
                active.start_embedded()

    def action_toggle_raw_keys(self) -> None:
        active = self._tab_panes.get(self._active_tab_id)
        if isinstance(active, AppSessionPane):
            active.toggle_raw_mode()

    def action_refresh_apps(self) -> None:
        ensure_directories()
        self._tuishi_apps, self._os_apps = discover_all_apps(self._os_name)
        for pane in self._tab_panes.values():
            if isinstance(pane, (HomeLauncherView, ScanView, AppManagerView)):
                pane.set_apps(self._tuishi_apps, self._os_apps)
            elif isinstance(pane, SettingsView):
                pane.refresh_disk_usage()
        self._log_global(
            f"apps refreshed: {len(self._tuishi_apps)} tuishi-apps, {len(self._os_apps)} apps/{self._os_name}",
            "cyan",
        )

    def action_fullscreen_active_tab(self) -> None:
        active = self._tab_panes.get(self._active_tab_id)
        if isinstance(active, (AppSessionPane, ScanView, GitHubTuisView)):
            self._set_in_app_fullscreen(not self._in_app_fullscreen)

    def action_native_console_active_tab(self) -> None:
        active = self._tab_panes.get(self._active_tab_id)
        if isinstance(active, AppSessionPane):
            if self._in_app_fullscreen:
                self._set_in_app_fullscreen(False)
            active.start_native_console()


def main() -> None:
    app = TuishiApp()
    app.run()


if __name__ == "__main__":
    main()
