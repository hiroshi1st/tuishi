"""Multiplexer UI widgets: Chrome tabs, 3-column launcher, ConPTY VT/RichLog session, and pure i18n."""

from __future__ import annotations

import subprocess
import threading
from dataclasses import dataclass
from datetime import datetime
from typing import Callable

from rich.segment import Segment
from rich.style import Style
from rich.text import Text
from textual import events, on
from textual.app import ComposeResult
from textual.binding import Binding
from textual.containers import Horizontal, HorizontalScroll, Vertical, VerticalScroll
from textual.message import Message
from textual.screen import ModalScreen
from textual.strip import Strip
from textual.widget import Widget
from textual.widgets import Button, Input, Label, ListItem, ListView, RichLog, Rule, Static

from tuishi_core import (
    DEFAULT_GITHUB_CURATED_LISTS,
    DEFAULT_KEYBINDINGS,
    ROOT_DIR,
    AppEntry,
    AppScanResult,
    DiskBreakdown,
    GitHubTuiRepo,
    ProcessEvent,
    ReleaseAsset,
    RequirementSpec,
    ResetReport,
    ShellOption,
    SubprocessManager,
    build_app_env,
    collect_disk_usage,
    detect_host_os,
    detect_os,
    discover_os_apps,
    download_and_install_release_asset,
    enrich_repo_metadata_streaming,
    fetch_curated_catalog,
    format_bytes,
    has_saved_github_cache,
    install_app_from_source,
    install_requirements_for_app,
    list_os_targets,
    parse_github_repo_slug,
    remove_installed_app,
    resolve_releases_streaming,
    scan_all_apps,
)

from .banners import HOME_LOGO_MODES, TUISHI_ASCII_BANNER, render_home_banner, render_home_banner_strips
from .i18n import tr
from .themes import TEXT_STYLE_PRESETS, TUISHI_THEMES, style_label, theme_label, theme_short_label

_TR_DAYS = ("Pzt", "Sal", "Çar", "Per", "Cum", "Cmt", "Paz")
_EN_DAYS = ("Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun")


class FocusTabBarRequested(Message):
    """Posted by child views when pressing Up at their top edge to move into the tab bar."""


@dataclass
class TabDescriptor:
    """Metadata for a Chrome-style multiplexer tab."""

    tab_id: str
    title: str
    closable: bool = True
    running: bool = False
    kind: str = "app"  # "home" | "ayarlar" | "logs" | "help" | "app"


class AppListItem(ListItem):
    """List item holding a dynamically discovered AppEntry."""

    def __init__(self, label_text: str, app_entry: AppEntry | None = None, *, is_empty: bool = False) -> None:
        super().__init__(Label(label_text), disabled=is_empty)
        self.app_entry = app_entry


class NavListView(ListView):
    """ListView that bubbles Up at index 0 to the tab bar and passes Left/Right to parent."""

    def on_key(self, event: events.Key) -> None:
        if event.key == "up" and (self.index is None or self.index <= 0):
            event.prevent_default()
            event.stop()
            self.post_message(FocusTabBarRequested())


class MuxTabButton(Button):
    """Chrome-style tab label button."""

    def __init__(self, label: str, tab_id: str) -> None:
        super().__init__(label, compact=True, classes="mux-tab-btn")
        self.tab_id = tab_id


class MuxTabCloseButton(Button):
    """Per-tab '×' close button inside a Chrome-style tab."""

    def __init__(self, tab_id: str) -> None:
        super().__init__("×", compact=True, classes="mux-tab-close")
        self.tab_id = tab_id


class MultiplexerTabBar(Vertical):
    """Chrome-style top tab bar with arrow-key navigation, per-tab '×', and '+' trigger."""

    class TabActivated(Message):
        def __init__(self, tab_id: str) -> None:
            self.tab_id = tab_id
            super().__init__()

    class NewTabRequested(Message):
        pass

    class CloseTabRequested(Message):
        def __init__(self, tab_id: str) -> None:
            self.tab_id = tab_id
            super().__init__()

    class TabBarExitDown(Message):
        pass

    DEFAULT_CSS = """
    MultiplexerTabBar {
        height: auto;
        background: $background;
    }
    #tab-bar-row {
        height: 1;
        padding: 0 1;
        background: $background;
        align: left middle;
    }
    #tab-strip {
        width: auto;
        height: 1;
        background: transparent;
        scrollbar-size-horizontal: 0;
        scrollbar-size-vertical: 0;
    }
    .chrome-tab {
        width: auto;
        height: 1;
        margin-right: 1;
        background: $foreground 5%;
        border-right: solid $foreground 18%;
    }
    #tab-strip.tabs-compact .chrome-tab {
        margin-right: 0;
    }
    .chrome-tab.tab-active {
        background: $foreground 16%;
        border-right: solid $accent 80%;
    }
    .mux-tab-btn {
        height: 1;
        min-width: 4;
        width: auto;
        padding: 0 1;
        border: none !important;
        background: transparent;
        color: $foreground 65%;
        text-style: none;
    }
    #tab-strip.tabs-compact .mux-tab-btn {
        min-width: 2;
        padding: 0;
    }
    .mux-tab-btn:hover, .mux-tab-btn:focus {
        background: $foreground 14%;
        color: #ffffff;
    }
    .chrome-tab.tab-active .mux-tab-btn {
        color: #ffffff;
        text-style: bold;
    }
    .mux-tab-close {
        height: 1;
        min-width: 3;
        width: auto;
        padding: 0;
        border: none !important;
        background: transparent;
        color: $foreground 50%;
    }
    .mux-tab-close:hover, .mux-tab-close:focus {
        background: $error 45%;
        color: #ffffff;
    }
    #btn-new-tab {
        height: 1;
        min-width: 3;
        width: auto;
        padding: 0;
        border: none !important;
        background: transparent;
        color: $foreground 85%;
        text-style: bold;
    }
    #btn-new-tab:hover, #btn-new-tab:focus {
        background: $foreground 16%;
        color: #ffffff;
    }
    #tab-bar-meta {
        width: 1fr;
        height: 1;
        content-align: right middle;
        text-align: right;
        color: $foreground 75%;
        padding: 0 1;
        text-wrap: nowrap;
        overflow: hidden;
    }
    #tab-divider-line {
        height: 1;
        color: $accent;
        margin: 0;
        padding: 0;
    }
    """

    def __init__(self, os_name: str = "", lang: str = "tr") -> None:
        super().__init__()
        self._os_name = os_name
        self._lang = lang
        self._tabs: list[TabDescriptor] = []
        self._active_tab_id: str = ""
        self._scroll_timer = None

    def _format_meta(self) -> str:
        now = datetime.now()
        clock_str = now.strftime("(%H:%M:%S)  %d.%m.%Y")
        os_bit = f"  ·  {tr(self._lang, 'system_prefix')}: {self._os_name}" if self._os_name else ""
        return f"{clock_str}{os_bit}"

    def compose(self) -> ComposeResult:
        with Horizontal(id="tab-bar-row"):
            yield HorizontalScroll(id="tab-strip")
            yield Button("+", id="btn-new-tab", compact=True)
            yield Static(self._format_meta(), id="tab-bar-meta")
        yield Rule(orientation="horizontal", id="tab-divider-line")

    def on_mount(self) -> None:
        self.call_after_refresh(self._tick_meta)
        self.set_interval(1.0, self._tick_meta)

    def on_resize(self, _event: events.Resize) -> None:
        if self.is_mounted and self._tabs:
            self.sync_tabs(self._tabs, self._active_tab_id)

    def set_language(self, lang: str) -> None:
        self._lang = lang
        if self.is_mounted:
            self._tick_meta()

    def set_os_name(self, os_name: str) -> None:
        self._os_name = os_name
        if self.is_mounted:
            self._tick_meta()

    def _tick_meta(self) -> None:
        if not self.is_mounted:
            return
        self.query_one("#tab-bar-meta", Static).update(self._format_meta())

    def _fit_tab_label(self, prefix: str, title: str, max_chars: int) -> str:
        full = f"{prefix}{title}"
        if len(full) <= max_chars:
            return full
        if max_chars <= 2:
            return full[:max_chars]
        return full[: max_chars - 1] + "…"

    def sync_tabs(self, tabs: list[TabDescriptor], active_tab_id: str) -> None:
        self._tabs = list(tabs)
        self._active_tab_id = active_tab_id
        strip = self.query_one("#tab-strip", HorizontalScroll)
        strip.remove_children()
        if not self._tabs:
            return

        row_w = self.size.width or (self.screen.size.width if self.screen else 115)
        meta_w = len(self._format_meta()) + 2
        plus_w = 4
        avail_strip = max(20, row_w - 2 - meta_w - plus_w)
        strip.styles.max_width = avail_strip

        full_widths = []
        for tab in self._tabs:
            prefix = "● " if tab.running else ""
            txt_w = max(4, len(f"{prefix}{tab.title}")) + 2
            close_w = 3 if tab.closable else 0
            full_widths.append(txt_w + close_w + 2)

        total_full = sum(full_widths)
        compact = total_full > avail_strip
        strip.set_class(compact, "tabs-compact")

        min_title_chars = 4
        max_title_len: int | None = None
        if compact:
            compact_sum = sum(
                max(2, len(("● " if t.running else "") + t.title)) + (3 if t.closable else 0) + 1
                for t in self._tabs
            )
            if compact_sum > avail_strip:
                fixed_overhead = sum((3 if t.closable else 0) + 1 for t in self._tabs)
                remaining_for_titles = max(len(self._tabs) * min_title_chars, avail_strip - fixed_overhead)
                max_title_len = max(min_title_chars, remaining_for_titles // len(self._tabs))

        boxes: list[Horizontal] = []
        for tab in self._tabs:
            prefix = "● " if tab.running else ""
            raw_title = tab.title
            label_text = (
                self._fit_tab_label(prefix, raw_title, max_title_len)
                if max_title_len is not None
                else f"{prefix}{raw_title}"
            )
            tab_children = [MuxTabButton(label_text, tab.tab_id)]
            if tab.closable:
                tab_children.append(MuxTabCloseButton(tab.tab_id))
            box = Horizontal(*tab_children, classes="chrome-tab")
            if tab.tab_id == active_tab_id:
                box.add_class("tab-active")
            boxes.append(box)
        strip.mount(*boxes)

        if self._scroll_timer is not None:
            self._scroll_timer.stop()
        self.call_after_refresh(self._scroll_active_into_view)
        self._scroll_timer = self.set_timer(0.12, self._scroll_active_into_view)

    def _scroll_active_into_view(self) -> None:
        self._scroll_timer = None
        if not self.is_mounted:
            return
        strip = self.query_one("#tab-strip", HorizontalScroll)
        active = next((c for c in strip.children if c.has_class("tab-active")), None)
        if active is None:
            return
        vr = active.virtual_region
        sw = strip.size.width
        if sw > 0 and vr.width > 0:
            if vr.x + vr.width > strip.scroll_x + sw:
                strip.scroll_to(x=max(0, vr.x + vr.width - sw), y=0, animate=False, force=True, immediate=True)
            elif vr.x < strip.scroll_x:
                strip.scroll_to(x=max(0, vr.x), y=0, animate=False, force=True, immediate=True)
        else:
            strip.scroll_to_widget(active, animate=False, force=True)

    def focus_active_tab(self) -> None:
        for btn in self.query("#tab-strip MuxTabButton"):
            if isinstance(btn, MuxTabButton) and btn.tab_id == self._active_tab_id:
                btn.focus()
                return
        self.query_one("#btn-new-tab", Button).focus()

    def on_key(self, event: events.Key) -> None:
        row_buttons = [w for w in self.query("#tab-bar-row Button") if w.display]
        focused = self.app.focused
        if focused not in row_buttons:
            return
        idx = row_buttons.index(focused)
        if event.key == "right":
            nxt = row_buttons[(idx + 1) % len(row_buttons)]
            nxt.focus()
            try:
                self.query_one("#tab-strip", HorizontalScroll).scroll_to_widget(nxt, animate=False)
            except Exception:
                pass
            event.prevent_default()
            event.stop()
        elif event.key == "left":
            prev = row_buttons[(idx - 1) % len(row_buttons)]
            prev.focus()
            try:
                self.query_one("#tab-strip", HorizontalScroll).scroll_to_widget(prev, animate=False)
            except Exception:
                pass
            event.prevent_default()
            event.stop()
        elif event.key == "down":
            event.prevent_default()
            event.stop()
            self.post_message(self.TabBarExitDown())

    @on(Button.Pressed)
    def _on_btn_pressed(self, event: Button.Pressed) -> None:
        btn = event.button
        if isinstance(btn, MuxTabButton):
            if btn.tab_id != self._active_tab_id:
                self.post_message(self.TabActivated(btn.tab_id))
            return
        if isinstance(btn, MuxTabCloseButton):
            self.post_message(self.CloseTabRequested(btn.tab_id))
            return
        if btn.id == "btn-new-tab":
            self.post_message(self.NewTabRequested())


class BannerDisplay(Widget):
    """High-speed Strip canvas that centers banners on theme background with zero hover overhead."""

    ALLOW_SELECT = False
    can_focus = False

    def __init__(self, *, id: str | None = None) -> None:
        super().__init__(id=id)
        self._lines: tuple[Strip, ...] = ()
        self._banner_cols: int = 40

    def set_banner(self, lines: tuple[Strip, ...], cols: int) -> None:
        height_changed = len(lines) != len(self._lines)
        self._lines = lines
        self._banner_cols = cols
        self.styles.height = max(1, len(lines))
        self.refresh(layout=height_changed)

    def get_content_width(self, container, viewport) -> int:
        return self._banner_cols

    def get_content_height(self, container, viewport, width: int) -> int:
        return max(1, len(self._lines))

    def render_line(self, y: int) -> Strip:
        width = max(1, self.size.width)
        bg = self.rich_style
        if y < 0 or y >= len(self._lines):
            return Strip.blank(width, bg)
        strip = self._lines[y]
        if strip.cell_length >= width:
            off = (strip.cell_length - width) // 2
            return strip.crop(off, off + width)
        left_pad = (width - strip.cell_length) // 2
        right_pad = width - strip.cell_length - left_pad
        segs: list[Segment] = []
        if left_pad > 0:
            segs.append(Segment(" " * left_pad, bg))
        segs.extend(strip._segments)
        if right_pad > 0:
            segs.append(Segment(" " * right_pad, bg))
        return Strip(segs, width)

    def on_mouse_move(self, event: events.MouseMove) -> None:
        event.stop()


class HomeLauncherView(Vertical):
    """3-column launcher: Banner + Tuishi General | Tuishi Apps | External Apps."""

    can_focus = True

    class OpenSectionRequested(Message):
        def __init__(self, section: str) -> None:
            self.section = section
            super().__init__()

    class OpenTerminalRequested(Message):
        pass

    class OpenScanRequested(Message):
        pass

    class OpenManageRequested(Message):
        pass

    class OpenGitHubRequested(Message):
        pass

    class LaunchAppRequested(Message):
        def __init__(self, app_entry: AppEntry) -> None:
            self.app_entry = app_entry
            super().__init__()

    DEFAULT_CSS = """
    HomeLauncherView {
        height: 1fr;
        background: transparent;
    }
    #home-banner-box {
        width: 100%;
        height: auto;
        padding: 1 2 0 2;
        align: center middle;
    }
    #home-banner-text {
        width: 100%;
        height: auto;
        color: $foreground 90%;
        text-style: bold;
        background: transparent;
    }
    #home-banner-text.banner-anim {
        width: 100%;
        background: transparent;
        padding: 0;
    }
    #home-meta-row {
        height: 1;
        width: 100%;
        align: center middle;
        margin-top: 1;
    }
    #home-clock {
        width: auto;
        color: $foreground 80%;
    }
    #home-os-badge {
        width: auto;
        color: $foreground 50%;
    }
    #home-banner-rule {
        color: $foreground 25%;
        margin: 1 0 0 0 !important;
    }
    #home-columns {
        height: 1fr;
        layout: horizontal;
    }
    #col-left {
        width: 30;
        padding: 0 2 1 2;
        border-right: solid $foreground 22%;
        background: transparent;
    }
    .home-nav-btn {
        width: 100%;
        min-width: 8;
        height: 1;
        border: none !important;
        padding: 0 1;
        margin-top: 1;
        content-align: left middle;
        text-align: left;
        background: transparent;
        color: #e8eaed;
        text-style: none;
    }
    .home-nav-btn:hover, .home-nav-btn:focus {
        background: $foreground 14%;
        color: #ffffff;
        text-style: bold;
    }
    .home-app-col {
        width: 1fr;
        padding: 0 2 1 2;
        background: transparent;
    }
    #col-tuishi-apps {
        border-right: solid $foreground 22%;
    }
    .col-header {
        height: 1;
        color: #f0f2f5;
        text-align: center;
        text-style: bold;
        margin: 0;
        padding: 0;
    }
    .col-rule {
        color: $foreground 18%;
        margin: 0 0 1 0 !important;
    }
    .home-app-list {
        height: 1fr;
        background: transparent;
        border: none;
        padding: 0;
        overflow-y: scroll;
        scrollbar-size-vertical: 1;
        scrollbar-color: $foreground 30%;
        scrollbar-color-hover: $foreground 50%;
        scrollbar-color-active: $foreground 75%;
        scrollbar-background: $foreground 6%;
        scrollbar-background-hover: $foreground 10%;
        scrollbar-background-active: $foreground 12%;
    }
    .home-app-list > ListItem {
        background: transparent;
        padding: 0 1;
        color: $foreground 75%;
    }
    .home-app-list > ListItem.--highlight {
        background: $foreground 12%;
        border-left: outer #ffffff;
        color: #ffffff;
        text-style: bold;
    }
    """

    def __init__(self, os_name: str, lang: str = "en", logo_mode: str = "tuishi-anim") -> None:
        super().__init__()
        self._os_name = os_name
        self._lang = lang
        self._logo_mode = logo_mode if logo_mode in HOME_LOGO_MODES else "tuishi-anim"
        self._logo_offset = 0.0
        self._logo_timer = None
        self._tuishi_apps: list[AppEntry] = []
        self._os_apps: list[AppEntry] = []

    def compose(self) -> ComposeResult:
        lines, cols = render_home_banner_strips(self._logo_mode, 0.0)
        banner = BannerDisplay(id="home-banner-text")
        banner.set_banner(lines, cols)
        with Vertical(id="home-banner-box"):
            yield banner
            yield Rule(orientation="horizontal", id="home-banner-rule")

        with Horizontal(id="home-columns"):
            with Vertical(id="col-left"):
                yield Static(tr(self._lang, "col_general"), id="col-general-header", classes="col-header")
                yield Rule(orientation="horizontal", classes="col-rule")
                yield Button(tr(self._lang, "btn_terminal"), id="btn-home-terminal", compact=True, classes="home-nav-btn")
                yield Button(tr(self._lang, "btn_scan"), id="btn-home-scan", compact=True, classes="home-nav-btn")
                yield Button(tr(self._lang, "btn_github"), id="btn-home-github", compact=True, classes="home-nav-btn")
                yield Button(tr(self._lang, "btn_manage"), id="btn-home-manage", compact=True, classes="home-nav-btn")
                yield Button(tr(self._lang, "btn_settings"), id="btn-home-ayarlar", compact=True, classes="home-nav-btn")
                yield Button(tr(self._lang, "btn_logs"), id="btn-home-logs", compact=True, classes="home-nav-btn")
                yield Button(tr(self._lang, "btn_help"), id="btn-home-help", compact=True, classes="home-nav-btn")

            with Vertical(id="col-tuishi-apps", classes="home-app-col"):
                yield Static(tr(self._lang, "col_tuishi_apps"), id="col-tuishi-header", classes="col-header")
                yield Rule(orientation="horizontal", classes="col-rule")
                yield NavListView(id="list-tuishi-apps", classes="home-app-list")

            with Vertical(id="col-external-apps", classes="home-app-col"):
                yield Static(tr(self._lang, "col_external_apps"), id="col-external-header", classes="col-header")
                yield Rule(orientation="horizontal", classes="col-rule")
                yield NavListView(id="list-external-apps", classes="home-app-list")

    def on_mount(self) -> None:
        self.call_after_refresh(self._sync_logo_animation)
        self._populate_lists()

    def on_resize(self, _event: events.Resize) -> None:
        if self.is_mounted:
            self._render_banner_frame()

    def on_unmount(self) -> None:
        if self._logo_timer is not None:
            self._logo_timer.stop()
            self._logo_timer = None

    def set_logo_mode(self, mode: str) -> None:
        self._logo_mode = mode if mode in HOME_LOGO_MODES else "tuishi-anim"
        self._logo_offset = 0.0
        if self.is_mounted:
            self._sync_logo_animation()

    def _sync_logo_animation(self) -> None:
        if self._logo_timer is not None:
            self._logo_timer.stop()
            self._logo_timer = None
        is_portrait = self._logo_mode in ("teto", "miku")
        is_wave = self._logo_mode == "tuishi-anim"
        try:
            self.query_one("#home-banner-text", BannerDisplay).set_class(is_portrait, "banner-anim")
        except Exception:
            pass
        self._render_banner_frame()
        if is_portrait:
            self._logo_timer = self.set_interval(0.14, self._tick_logo)
        elif is_wave:
            self._logo_timer = self.set_interval(0.08, self._tick_logo)

    def _tick_logo(self) -> None:
        if not self.is_mounted:
            return
        if self._logo_mode in ("teto", "miku"):
            self._logo_offset = (int(self._logo_offset) + 1) % 5
            self._render_banner_frame()
        elif self._logo_mode == "tuishi-anim":
            self._logo_offset = (int(self._logo_offset) + 1) % 24
            self._render_banner_frame()

    def _render_banner_frame(self) -> None:
        if not self.is_mounted:
            return
        avail_w = max(50, (self.size.width or 116) - 6)
        sh = self.screen.size.height if self.screen else 40
        target_rows = 10 if sh < 32 else (12 if sh < 36 else 14)
        lines, cols = render_home_banner_strips(
            self._logo_mode, self._logo_offset, max_width=avail_w, max_rows=target_rows
        )
        self.query_one("#home-banner-text", BannerDisplay).set_banner(lines, cols)

    def set_language(self, lang: str) -> None:
        self._lang = lang
        if not self.is_mounted:
            return
        self.query_one("#col-general-header", Static).update(tr(lang, "col_general"))
        self.query_one("#col-tuishi-header", Static).update(tr(lang, "col_tuishi_apps"))
        self.query_one("#col-external-header", Static).update(tr(lang, "col_external_apps"))
        self.query_one("#btn-home-terminal", Button).label = tr(lang, "btn_terminal")
        self.query_one("#btn-home-scan", Button).label = tr(lang, "btn_scan")
        self.query_one("#btn-home-github", Button).label = tr(lang, "btn_github")
        self.query_one("#btn-home-manage", Button).label = tr(lang, "btn_manage")
        self.query_one("#btn-home-ayarlar", Button).label = tr(lang, "btn_settings")
        self.query_one("#btn-home-logs", Button).label = tr(lang, "btn_logs")
        self.query_one("#btn-home-help", Button).label = tr(lang, "btn_help")
        self._populate_lists()

    def set_apps(self, tuishi_apps: list[AppEntry], os_apps: list[AppEntry]) -> None:
        self._tuishi_apps = list(tuishi_apps)
        self._os_apps = list(os_apps)
        if self.is_mounted:
            self._populate_lists()

    def _populate_lists(self) -> None:
        t_list = self.query_one("#list-tuishi-apps", NavListView)
        e_list = self.query_one("#list-external-apps", NavListView)
        t_list.clear()
        e_list.clear()

        if self._tuishi_apps:
            for app in self._tuishi_apps:
                t_list.append(AppListItem(f"  {app.name}", app_entry=app))
            t_list.index = None
        else:
            t_list.append(AppListItem(tr(self._lang, "empty_results"), is_empty=True))

        if self._os_apps:
            for app in self._os_apps:
                e_list.append(AppListItem(f"  {app.name}", app_entry=app))
            e_list.index = None
        else:
            e_list.append(AppListItem(tr(self._lang, "empty_results"), is_empty=True))

    def focus_default(self) -> None:
        if self.is_mounted:
            # Focus container itself so neither ai-agent nor concord looks pre-selected on startup
            self.focus()

    def on_key(self, event: events.Key) -> None:
        focused = self.app.focused
        if focused is None:
            return
        fid = focused.id or ""
        left_order = [
            "#btn-home-terminal",
            "#btn-home-scan",
            "#btn-home-github",
            "#btn-home-manage",
            "#btn-home-ayarlar",
            "#btn-home-logs",
            "#btn-home-help",
        ]
        t_list = self.query_one("#list-tuishi-apps", NavListView)
        e_list = self.query_one("#list-external-apps", NavListView)

        # From neutral Home focus, arrow keys enter columns or tab bar seamlessly
        if focused is self:
            if event.key == "up":
                self.post_message(FocusTabBarRequested())
                event.prevent_default()
                event.stop()
                return
            if event.key == "down":
                self.query_one(left_order[0]).focus()
                event.prevent_default()
                event.stop()
                return
            if event.key == "left":
                self.query_one(left_order[0]).focus()
                event.prevent_default()
                event.stop()
                return
            if event.key == "right":
                t_list.focus()
                if t_list.index is None and self._tuishi_apps:
                    t_list.index = 0
                event.prevent_default()
                event.stop()
                return

        if f"#{fid}" in left_order:
            idx = left_order.index(f"#{fid}")
            if event.key == "up":
                event.prevent_default()
                event.stop()
                if idx == 0:
                    self.post_message(FocusTabBarRequested())
                else:
                    self.query_one(left_order[idx - 1]).focus()
                return
            if event.key == "down":
                nxt = left_order[(idx + 1) % len(left_order)]
                self.query_one(nxt).focus()
                event.prevent_default()
                event.stop()
                return
            if event.key == "right":
                t_list.focus()
                if t_list.index is None and self._tuishi_apps:
                    t_list.index = 0
                event.prevent_default()
                event.stop()
                return

        if focused is t_list:
            if event.key == "left":
                self.query_one("#btn-home-terminal", Button).focus()
                event.prevent_default()
                event.stop()
            elif event.key == "right":
                e_list.focus()
                if e_list.index is None and self._os_apps:
                    e_list.index = 0
                event.prevent_default()
                event.stop()
        elif focused is e_list:
            if event.key == "left":
                t_list.focus()
                if t_list.index is None and self._tuishi_apps:
                    t_list.index = 0
                event.prevent_default()
                event.stop()

    @on(Button.Pressed)
    def _on_nav_button(self, event: Button.Pressed) -> None:
        bid = event.button.id or ""
        if bid == "btn-home-terminal":
            self.post_message(self.OpenTerminalRequested())
        elif bid == "btn-home-scan":
            self.post_message(self.OpenScanRequested())
        elif bid == "btn-home-github":
            self.post_message(self.OpenGitHubRequested())
        elif bid == "btn-home-manage":
            self.post_message(self.OpenManageRequested())
        elif bid == "btn-home-ayarlar":
            self.post_message(self.OpenSectionRequested("ayarlar"))
        elif bid == "btn-home-logs":
            self.post_message(self.OpenSectionRequested("logs"))
        elif bid == "btn-home-help":
            self.post_message(self.OpenSectionRequested("help"))

    @on(ListView.Selected, "#list-tuishi-apps")
    @on(ListView.Selected, "#list-external-apps")
    def _on_app_selected(self, event: ListView.Selected) -> None:
        if isinstance(event.item, AppListItem) and event.item.app_entry is not None:
            self.post_message(self.LaunchAppRequested(event.item.app_entry))


class VTDisplay(Static):
    """Focusable 2D VT/ANSI canvas forwarding resize & mouse events to ConPTY/PTY."""

    ALLOW_SELECT = False
    can_focus = True

    def __init__(self, content: str = "", *, id: str | None = None) -> None:
        super().__init__(content, id=id, markup=False)
        self._runner: SubprocessManager | None = None
        self._last_motion: tuple[int, int, int] | None = None
        self._last_hover_at: float = 0.0
        self._resize_timer = None
        self._pending_size: tuple[int, int] | None = None

    def on_key(self, event: events.Key) -> None:
        # Forward Tab/Shift+Tab cleanly to running TUI apps (e.g. ai-agent) instead of moving focus out of VTDisplay.
        if self._runner is not None and self._runner.is_running and event.key in ("tab", "shift+tab", "backtab"):
            mapped = "shift+tab" if event.key in ("shift+tab", "backtab") else "tab"
            if self._runner.send_key_name(mapped):
                event.prevent_default()
                event.stop()

    def bind_runner(self, runner: SubprocessManager) -> None:
        self._runner = runner

    def on_resize(self, event: events.Resize) -> None:
        if self._runner is None:
            return
        self._pending_size = (event.size.width, event.size.height)
        if self._resize_timer is not None:
            self._resize_timer.stop()
        self._resize_timer = self.set_timer(0.05, self._flush_resize)

    def _flush_resize(self) -> None:
        self._resize_timer = None
        if self._runner is not None and self._pending_size is not None:
            w, h = self._pending_size
            self._runner.resize(w, h)

    def _btn_code(self, button: int) -> int:
        # 0 = no button held (hover -> SGR 35), 1 = left (0), 2 = middle (1), 3 = right (2)
        return {0: 3, 1: 0, 2: 1, 3: 2}.get(button, 3)

    def on_mouse_down(self, event: events.MouseDown) -> None:
        self.focus()
        event.stop()
        event.prevent_default()
        if self._runner is not None and self._runner.is_running:
            self._last_motion = None
            self._runner.send_mouse_event(
                self._btn_code(event.button),
                event.x + 1,
                event.y + 1,
                pressed=True,
                shift=event.shift,
                alt=event.meta,
                ctrl=event.ctrl,
            )

    def on_mouse_up(self, event: events.MouseUp) -> None:
        event.stop()
        event.prevent_default()
        if self._runner is not None and self._runner.is_running:
            self._last_motion = None
            self._runner.send_mouse_event(
                self._btn_code(event.button),
                event.x + 1,
                event.y + 1,
                pressed=False,
                shift=event.shift,
                alt=event.meta,
                ctrl=event.ctrl,
            )

    def on_mouse_move(self, event: events.MouseMove) -> None:
        if self._runner is not None and self._runner.is_running:
            if self._runner.mouse_any_event or event.button != 0:
                event.stop()
                if event.button == 0:
                    import time as _t
                    now = _t.monotonic()
                    if now - self._last_hover_at < 0.05:
                        return
                    self._last_hover_at = now
                key = (event.x, event.y, event.button)
                if key == self._last_motion:
                    return
                self._last_motion = key
                self._runner.send_mouse_event(
                    self._btn_code(event.button),
                    event.x + 1,
                    event.y + 1,
                    pressed=True,
                    motion=True,
                    shift=event.shift,
                    alt=event.meta,
                    ctrl=event.ctrl,
                )

    def on_mouse_scroll_up(self, event: events.MouseScrollUp) -> None:
        event.stop()
        event.prevent_default()
        if self._runner is not None and self._runner.is_running:
            if self._runner.mouse_enabled:
                self._runner.send_mouse_event(
                    0, event.x + 1, event.y + 1, scroll_delta=-1,
                    shift=event.shift, alt=event.meta, ctrl=event.ctrl,
                )
            else:
                self._runner.send_key_name("up")

    def on_mouse_scroll_down(self, event: events.MouseScrollDown) -> None:
        event.stop()
        event.prevent_default()
        if self._runner is not None and self._runner.is_running:
            if self._runner.mouse_enabled:
                self._runner.send_mouse_event(
                    0, event.x + 1, event.y + 1, scroll_delta=1,
                    shift=event.shift, alt=event.meta, ctrl=event.ctrl,
                )
            else:
                self._runner.send_key_name("down")


class AppSessionPane(Vertical):
    """Per-tab embedded ConPTY/PTY workspace matching the full-area sketch."""

    class StateChanged(Message):
        def __init__(self, tab_id: str, running: bool) -> None:
            self.tab_id = tab_id
            self.running = running
            super().__init__()

    class CloseRequested(Message):
        def __init__(self, tab_id: str) -> None:
            self.tab_id = tab_id
            super().__init__()

    class ToggleFullscreenRequested(Message):
        pass

    class LaunchNativeConsoleRequested(Message):
        pass

    class _VtFrameReady(Message):
        pass

    DEFAULT_CSS = """
    AppSessionPane {
        height: 1fr;
        padding: 0;
        background: transparent;
    }
    #session-topbar {
        height: 1;
        padding: 0 1;
        background: $surface;
        align: left middle;
    }
    #session-toolbar {
        width: auto;
        height: 1;
    }
    #session-path {
        width: 1fr;
        min-width: 12;
        height: 1;
        padding: 0 1;
        border-left: solid $foreground 20%;
        color: $foreground 75%;
        text-wrap: nowrap;
        text-overflow: ellipsis;
        overflow: hidden;
    }
    #session-status {
        width: auto;
        height: 1;
        padding: 0 1;
        border-left: solid $foreground 20%;
        color: $foreground 75%;
    }
    #session-topbar-rule {
        height: 1;
        color: $foreground 20%;
        margin: 0;
        padding: 0;
    }
    .sess-btn {
        height: 1;
        min-width: 5;
        width: auto;
        padding: 0 1;
        margin-right: 1;
        border: none !important;
        background: $foreground 10%;
        color: #e8eaed;
        text-style: none;
    }
    .sess-btn:hover, .sess-btn:focus {
        background: $foreground 22%;
        color: #ffffff;
    }
    .sess-btn.raw-active {
        background: $accent 50%;
        color: #ffffff;
        text-style: bold;
    }
    #session-log {
        height: 1fr;
        padding: 0 1;
        background: $background;
        border: none;
        overflow-y: scroll;
        scrollbar-size-vertical: 1;
        scrollbar-color: $foreground 30%;
        scrollbar-background: $foreground 6%;
    }
    #session-vt {
        width: 100%;
        height: 1fr;
        padding: 0;
        background: $background;
        border: none;
        text-wrap: nowrap;
        text-overflow: clip;
        overflow-x: hidden;
        overflow-y: hidden;
        display: none;
    }
    #session-stdin-bar {
        height: 1;
        margin: 0;
        padding: 0 1;
        background: $surface;
        border-top: solid $foreground 18%;
        align: left middle;
    }
    #session-input {
        width: 1fr;
        height: 1;
        border: none !important;
        padding: 0 1;
        background: $foreground 8%;
        color: #ffffff;
    }
    #session-input:focus {
        background: $foreground 14%;
    }
    .sess-key-btn {
        height: 1;
        min-width: 3;
        width: auto;
        padding: 0 1;
        margin-left: 1;
        border: none !important;
        background: $foreground 10%;
        color: #e8eaed;
    }
    .sess-key-btn:hover, .sess-key-btn:focus {
        background: $foreground 22%;
        color: #ffffff;
    }
    """

    def __init__(
        self,
        tab_id: str,
        app_entry: AppEntry,
        on_global_log: Callable[[str, str], None],
        auto_start: str | None = None,
        lang: str = "tr",
        keybindings: dict[str, str] | None = None,
    ) -> None:
        super().__init__()
        self.tab_id = tab_id
        self.app_entry = app_entry
        self._on_global_log = on_global_log
        self._auto_start = auto_start
        self._lang = lang
        self._keybindings: dict[str, str] = dict(DEFAULT_KEYBINDINGS)
        if keybindings:
            self._keybindings.update(keybindings)
        self._main_thread_id = threading.get_ident()
        self._runner = SubprocessManager(self._on_runner_event)
        self._raw_key_mode = False
        self._vt_active = False
        self._cmd_history: list[str] = []
        self._history_idx: int | None = None
        self._vt_ui_lock = threading.Lock()
        self._pending_vt_frame: Text | None = None
        self._vt_flush_pending = False

    def _btn_with_key(self, label: str, action: str) -> Text:
        k = self._keybindings.get(action, DEFAULT_KEYBINDINGS.get(action, ""))
        if not k:
            return Text(label, style="#e8eaed")
        return Text.assemble((k, "bold #ff9e44"), (" ", ""), (label, "#e8eaed"))

    @property
    def is_running(self) -> bool:
        return self._runner.is_running

    def _display_path(self) -> str:
        target = self.app_entry.executable or self.app_entry.directory
        try:
            return target.resolve().relative_to(ROOT_DIR.resolve()).as_posix()
        except ValueError:
            return str(target)

    def compose(self) -> ComposeResult:
        path_text = self._display_path()
        with Horizontal(id="session-topbar"):
            with Horizontal(id="session-toolbar"):
                yield Button(self._btn_with_key(tr(self._lang, "sess_start"), "toggle_process"), id="btn-sess-toggle", compact=True, classes="sess-btn")
                yield Button(self._btn_with_key(tr(self._lang, "sess_fullscreen"), "fullscreen"), id="btn-sess-fullscreen", compact=True, classes="sess-btn")
                yield Button(self._btn_with_key(tr(self._lang, "sess_native"), "native_console"), id="btn-sess-native", compact=True, classes="sess-btn")
                yield Button(self._btn_with_key(tr(self._lang, "sess_raw_off"), "toggle_raw"), id="btn-sess-raw", compact=True, classes="sess-btn")
                yield Button(tr(self._lang, "sess_clear"), id="btn-sess-clear", compact=True, classes="sess-btn")
                yield Button(self._btn_with_key(tr(self._lang, "sess_close"), "close_tab"), id="btn-sess-close", compact=True, classes="sess-btn")
            yield Static(path_text, id="session-path", markup=False)
            yield Static(tr(self._lang, "status_ready"), id="session-status")
        yield Rule(orientation="horizontal", id="session-topbar-rule")

        yield RichLog(id="session-log", highlight=True, markup=False, wrap=True, auto_scroll=True)
        yield VTDisplay("", id="session-vt")

        with Horizontal(id="session-stdin-bar"):
            yield Input(placeholder=tr(self._lang, "sess_input_ph"), id="session-input")
            yield Button(tr(self._lang, "key_enter"), id="btn-skey-enter", compact=True, classes="sess-key-btn")
            yield Button("↑", id="btn-skey-up", compact=True, classes="sess-key-btn")
            yield Button("↓", id="btn-skey-down", compact=True, classes="sess-key-btn")
            yield Button("←", id="btn-skey-left", compact=True, classes="sess-key-btn")
            yield Button("→", id="btn-skey-right", compact=True, classes="sess-key-btn")
            yield Button("ctrl+c", id="btn-skey-ctrlc", compact=True, classes="sess-key-btn")
            yield Button("ctrl+d", id="btn-skey-ctrld", compact=True, classes="sess-key-btn")

    def on_mount(self) -> None:
        self.query_one("#session-vt", VTDisplay).bind_runner(self._runner)
        if self._auto_start == "fullscreen":
            self.call_after_refresh(self.start_embedded)
        elif self._auto_start == "embedded":
            self.call_after_refresh(self.start_embedded)

    def on_resize(self, event: events.Resize) -> None:
        if not self._vt_active:
            cols = max(40, event.size.width - 2)
            rows = max(10, event.size.height - 3)
            self._runner.resize(cols, rows)

    def set_fullscreen_chrome(self, fullscreen: bool) -> None:
        """Hide/show the session topbar so the app uses 100% of the screen."""
        if not self.is_mounted:
            return
        self.query_one("#session-topbar", Horizontal).display = not fullscreen
        self.query_one("#session-topbar-rule", Rule).display = not fullscreen
        self.call_after_refresh(self.focus_default)

    def focus_default(self) -> None:
        if not self.is_mounted:
            return
        if self._vt_active:
            self.query_one("#session-vt", VTDisplay).focus()
        else:
            self.query_one("#session-input", Input).focus()

    def update_keybindings(self, keybindings: dict[str, str]) -> None:
        self._keybindings.update(keybindings)
        if not self.is_mounted:
            return
        lang = self._lang
        running = self._runner.is_running
        self.query_one("#btn-sess-toggle", Button).label = self._btn_with_key(
            tr(lang, "sess_stop" if running else "sess_start"), "toggle_process"
        )
        self.query_one("#btn-sess-fullscreen", Button).label = self._btn_with_key(tr(lang, "sess_fullscreen"), "fullscreen")
        self.query_one("#btn-sess-native", Button).label = self._btn_with_key(tr(lang, "sess_native"), "native_console")
        self.query_one("#btn-sess-raw", Button).label = self._btn_with_key(
            tr(lang, "sess_raw_on" if self._raw_key_mode else "sess_raw_off"),
            "toggle_raw",
        )
        self.query_one("#btn-sess-close", Button).label = self._btn_with_key(tr(lang, "sess_close"), "close_tab")

    def set_language(self, lang: str) -> None:
        self._lang = lang
        if not self.is_mounted:
            return
        running = self._runner.is_running
        self.query_one("#btn-sess-toggle", Button).label = self._btn_with_key(
            tr(lang, "sess_stop" if running else "sess_start"), "toggle_process"
        )
        self.query_one("#btn-sess-fullscreen", Button).label = self._btn_with_key(tr(lang, "sess_fullscreen"), "fullscreen")
        self.query_one("#btn-sess-native", Button).label = self._btn_with_key(tr(lang, "sess_native"), "native_console")
        self.query_one("#btn-sess-raw", Button).label = self._btn_with_key(
            tr(lang, "sess_raw_on" if self._raw_key_mode else "sess_raw_off"),
            "toggle_raw",
        )
        self.query_one("#btn-sess-clear", Button).label = tr(lang, "sess_clear")
        self.query_one("#btn-sess-close", Button).label = self._btn_with_key(tr(lang, "sess_close"), "close_tab")
        self.query_one("#session-input", Input).placeholder = tr(lang, "sess_input_ph")
        self.query_one("#btn-skey-enter", Button).label = tr(lang, "key_enter")
        self.query_one("#session-status", Static).update(
            tr(lang, "status_running" if running else "status_ready")
        )

    def write_system(self, message: str, style: str = "cyan") -> None:
        if not self.is_mounted:
            return
        log = self.query_one("#session-log", RichLog)
        ts = datetime.now().strftime("%H:%M:%S")
        log.write(Text.assemble((f"[{ts}] ", "dim"), (message, style)))

    def _set_vt_mode(self, active: bool) -> None:
        if self._vt_active == active:
            return
        self._vt_active = active
        log = self.query_one("#session-log", RichLog)
        vt = self.query_one("#session-vt", VTDisplay)
        stdin_bar = self.query_one("#session-stdin-bar", Horizontal)
        raw_btn = self.query_one("#btn-sess-raw", Button)

        log.display = not active
        stdin_bar.display = not active
        raw_btn.display = not active
        vt.display = active
        if active:
            def _sync_vt_size() -> None:
                if vt.size.width >= 20 and vt.size.height >= 8:
                    self._runner.resize(vt.size.width, vt.size.height)
                vt.focus()
            self.call_after_refresh(_sync_vt_size)

    def start_embedded(self) -> None:
        if not self.app_entry.is_launchable:
            self.write_system(tr(self._lang, "msg_no_exe", name=self.app_entry.name), "red")
            return
        self._set_vt_mode(False)
        cols = max(40, self.size.width) if self.size.width > 10 else 110
        rows = max(12, self.size.height - 2) if self.size.height > 10 else 32
        cmd_str = " ".join(self.app_entry.command)
        self.write_system(tr(self._lang, "msg_starting", cmd=cmd_str), "bold white")
        env_summary = self._runner.start(self.app_entry, cols=cols, rows=rows, lang=self._lang)
        if env_summary is not None:
            self.write_system(f"PATH += {env_summary['PATH_PREFIX']}", "dim")
            self.write_system(f"XDG_CONFIG_HOME = {env_summary['XDG_CONFIG_HOME']}", "dim")
            self.write_system(f"XDG_STATE_HOME  = {env_summary['XDG_STATE_HOME']}", "dim")
            self._on_global_log(
                f"[{self.app_entry.name}] embedded | XDG_CONFIG_HOME={env_summary['XDG_CONFIG_HOME']}",
                "cyan",
            )
            self._set_running(True)
            if self.app_entry.kind == "shell":
                self._set_vt_mode(True)
                self.query_one("#session-vt", VTDisplay).focus()
            else:
                self.query_one("#session-input", Input).focus()

    def start_native_console(self) -> None:
        """Temporarily hand the outer terminal directly to the app for native Sixel/Kitty graphics."""
        if not self.app_entry.is_launchable:
            self.write_system(tr(self._lang, "msg_no_exe", name=self.app_entry.name), "red")
            return
        self._runner.stop(wait_timeout=1.5)
        self._set_running(False)
        self._set_vt_mode(False)
        env, env_summary = build_app_env(self.app_entry)
        cwd = str(self.app_entry.executable.parent if self.app_entry.executable else self.app_entry.directory)
        self.write_system(tr(self._lang, "msg_fs_start", name=self.app_entry.name), "bold white")
        self._on_global_log(
            f"[{self.app_entry.name}] native console | PATH+={env_summary['PATH_PREFIX']}",
            "magenta",
        )

        rc: int | None = None
        err: str | None = None
        with self.app.suspend():
            try:
                completed = subprocess.run(self.app_entry.command, cwd=cwd, env=env)
                rc = completed.returncode
            except OSError as exc:
                err = str(exc)

        if err is not None:
            self.write_system(tr(self._lang, "msg_fs_err", err=err), "red")
        else:
            self.write_system(tr(self._lang, "msg_fs_done", code=rc), "green")
            self._on_global_log(f"[{self.app_entry.name}] native console exit: {rc}", "dim")
        self.call_after_refresh(self.focus_default)

    def stop_process(self, quiet: bool = False) -> None:
        if self._runner.is_running:
            if not quiet and self.is_mounted:
                self.write_system(tr(self._lang, "msg_stopping"), "yellow")
            self._runner.stop()
            if not quiet and self.is_mounted:
                self._set_running(False)
            self._on_global_log(f"[{self.app_entry.name}] stopped", "yellow")

    def _set_running(self, running: bool) -> None:
        if not self.is_mounted:
            return
        try:
            lbl = self.query_one("#session-status", Static)
            lbl.update(tr(self._lang, "status_running" if running else "status_stopped"))
            self.query_one("#btn-sess-toggle", Button).label = self._btn_with_key(
                tr(self._lang, "sess_stop" if running else "sess_start"), "toggle_process"
            )
            self.query_one("#btn-sess-clear", Button).display = not running
            self.post_message(self.StateChanged(self.tab_id, running))
        except Exception:
            pass

    def _on_runner_event(self, event: ProcessEvent) -> None:
        if event.kind == "vt_frame" and event.rich_text is not None:
            if threading.get_ident() == self._main_thread_id:
                self._handle_event(event)
                return
            # Non-blocking frame coalescing keeps the ConPTY reader thread from stalling when child TUIs burst output.
            with self._vt_ui_lock:
                self._pending_vt_frame = event.rich_text
                should_post = not self._vt_flush_pending
                if should_post:
                    self._vt_flush_pending = True
            if should_post:
                try:
                    self.post_message(self._VtFrameReady())
                except Exception:
                    pass
            return
        if threading.get_ident() == self._main_thread_id:
            self._handle_event(event)
        else:
            try:
                self.app.call_from_thread(self._handle_event, event)
            except Exception:
                pass

    @on(_VtFrameReady)
    def _on_vt_frame_ready(self) -> None:
        with self._vt_ui_lock:
            frame = self._pending_vt_frame
            self._pending_vt_frame = None
            self._vt_flush_pending = False
        if frame is not None and self.is_mounted:
            self._set_vt_mode(True)
            self.query_one("#session-vt", VTDisplay).update(frame)

    def _handle_event(self, event: ProcessEvent) -> None:
        if not self.is_mounted:
            return
        log = self.query_one("#session-log", RichLog)
        vt = self.query_one("#session-vt", VTDisplay)
        if event.kind == "started":
            self.write_system(tr(self._lang, "msg_started", text=event.text), "green")
        elif event.kind == "output":
            log.write(Text.from_ansi(event.text))
        elif event.kind == "vt_frame" and event.rich_text is not None:
            self._set_vt_mode(True)
            vt.update(event.rich_text)
        elif event.kind == "error":
            self.write_system(event.text, "red")
            self._on_global_log(f"[{self.app_entry.name}] error: {event.text}", "red")
        elif event.kind == "exited":
            self._set_vt_mode(False)
            self.write_system(tr(self._lang, "msg_exited", code=event.returncode), "yellow")
            self._set_running(False)
            self._on_global_log(f"[{self.app_entry.name}] exit code: {event.returncode}", "dim")

    def toggle_raw_mode(self, force: bool | None = None) -> bool:
        self._raw_key_mode = (not self._raw_key_mode) if force is None else force
        btn = self.query_one("#btn-sess-raw", Button)
        if self._raw_key_mode:
            btn.label = self._btn_with_key(tr(self._lang, "sess_raw_on"), "toggle_raw")
            btn.add_class("raw-active")
            target = self.query_one("#session-vt" if self._vt_active else "#session-log")
            target.focus()
            self.write_system(tr(self._lang, "msg_raw_on"), "yellow")
        else:
            btn.label = self._btn_with_key(tr(self._lang, "sess_raw_off"), "toggle_raw")
            btn.remove_class("raw-active")
            self.query_one("#session-input", Input).focus()
        return self._raw_key_mode

    def on_key(self, event: events.Key) -> None:
        focused = self.app.focused

        # Pressing Up from top toolbar jumps into the multiplexer tab bar
        toolbar_btns = list(self.query("#session-toolbar Button"))
        if focused in toolbar_btns and event.key == "up":
            event.prevent_default()
            event.stop()
            self.post_message(FocusTabBarRequested())
            return

        # Command history Up/Down in #session-input
        inp = self.query_one("#session-input", Input)
        if focused is inp:
            if event.key == "up" and self._cmd_history:
                if self._history_idx is None:
                    self._history_idx = len(self._cmd_history) - 1
                elif self._history_idx > 0:
                    self._history_idx -= 1
                inp.value = self._cmd_history[self._history_idx]
                inp.cursor_position = len(inp.value)
                event.prevent_default()
                event.stop()
                return
            if event.key == "down" and self._cmd_history and self._history_idx is not None:
                if self._history_idx < len(self._cmd_history) - 1:
                    self._history_idx += 1
                    inp.value = self._cmd_history[self._history_idx]
                else:
                    self._history_idx = None
                    inp.value = ""
                inp.cursor_position = len(inp.value)
                event.prevent_default()
                event.stop()
                return

        # When live VTDisplay is focused, forward ALL keys directly to ConPTY (no ham tuş toggle needed!)
        kb = getattr(self.app, "_settings", {}).get("keybindings", DEFAULT_KEYBINDINGS)
        pass_through = {
            kb.get("prev_tab", "alt+left"),
            kb.get("next_tab", "alt+right"),
            "f11",
            kb.get("fullscreen", "f6"),
            kb.get("native_console", "ctrl+f6"),
            kb.get("toggle_process", "f3"),
            kb.get("close_tab", "ctrl+w"),
            kb.get("new_tab", "ctrl+t"),
            kb.get("quit", "ctrl+q"),
            kb.get("open_settings", "f2"),
            kb.get("refresh_apps", "f5"),
        }
        vt = self.query_one("#session-vt", VTDisplay)
        if focused is vt and self._runner.is_running:
            # Keep global multiplexer shortcuts working
            if event.key in pass_through:
                return
            if self._runner.send_key_name(event.key) or (event.character and self._runner.send_raw(event.character)):
                event.prevent_default()
                event.stop()
                return

        # When #session-log is focused and process is running, forward nav keys directly
        if focused is self.query_one("#session-log", RichLog) and self._runner.is_running and not self._raw_key_mode:
            if event.key in ("up", "down", "left", "right", "enter", "tab", "escape"):
                if self._runner.send_key_name(event.key):
                    event.prevent_default()
                    event.stop()
                    return

        if not self._raw_key_mode:
            return
        if event.key == kb.get("toggle_raw", "f4"):
            self.toggle_raw_mode(False)
            event.prevent_default()
            event.stop()
            return
        if self._runner.is_running:
            if self._runner.send_key_name(event.key) or (event.character and self._runner.send_raw(event.character)):
                event.prevent_default()
                event.stop()

    @on(Input.Submitted, "#session-input")
    def _on_input_submit(self, event: Input.Submitted) -> None:
        val = event.value
        event.input.value = ""
        self._history_idx = None
        if val.strip():
            self._cmd_history.append(val)
        if not self._runner.is_running:
            self.write_system(tr(self._lang, "msg_no_proc"), "yellow")
            return
        if self._runner.send_line(val):
            self.query_one("#session-log", RichLog).write(Text(f"› {val}", style="bold white"))

    @on(Button.Pressed)
    def _on_btn(self, event: Button.Pressed) -> None:
        bid = event.button.id or ""
        if bid == "btn-sess-toggle":
            if self._runner.is_running:
                self.stop_process()
            else:
                self.start_embedded()
        elif bid == "btn-sess-fullscreen":
            self.post_message(self.ToggleFullscreenRequested())
        elif bid == "btn-sess-native":
            self.post_message(self.LaunchNativeConsoleRequested())
        elif bid == "btn-sess-raw":
            self.toggle_raw_mode()
        elif bid == "btn-sess-clear":
            self.query_one("#session-log", RichLog).clear()
        elif bid == "btn-sess-close":
            self.post_message(self.CloseRequested(self.tab_id))
        elif bid == "btn-skey-enter":
            self._runner.send_key_name("enter")
        elif bid == "btn-skey-up":
            self._runner.send_key_name("up")
        elif bid == "btn-skey-down":
            self._runner.send_key_name("down")
        elif bid == "btn-skey-left":
            self._runner.send_key_name("left")
        elif bid == "btn-skey-right":
            self._runner.send_key_name("right")
        elif bid == "btn-skey-ctrlc":
            self._runner.send_key_name("ctrl+c")
        elif bid == "btn-skey-ctrld":
            self._runner.send_eof()


class LogsView(Vertical):
    """Global platform and multiplexer RichLog viewer."""

    DEFAULT_CSS = """
    LogsView {
        height: 1fr;
        padding: 1 2;
        background: transparent;
    }
    #logs-header {
        height: auto;
        margin-bottom: 1;
        align: left middle;
    }
    #logs-title {
        width: 1fr;
        color: #ffffff;
        text-style: bold;
    }
    #btn-logs-clear {
        height: 1;
        min-width: 10;
        border: none !important;
        padding: 0 2;
        background: $foreground 10%;
        color: #e8eaed;
    }
    #btn-logs-clear:hover, #btn-logs-clear:focus {
        background: $foreground 22%;
        color: #ffffff;
    }
    #global-richlog {
        height: 1fr;
        padding: 1 2;
        background: $surface;
        border: solid $foreground 18%;
        overflow-y: scroll;
        scrollbar-size-vertical: 1;
        scrollbar-color: $foreground 30%;
        scrollbar-background: $foreground 6%;
    }
    """

    def __init__(self, lang: str = "tr") -> None:
        super().__init__()
        self._lang = lang
        self._pending_logs: list[tuple[str, str]] = []

    def compose(self) -> ComposeResult:
        with Horizontal(id="logs-header"):
            yield Static(tr(self._lang, "logs_title"), id="logs-title")
            yield Button(tr(self._lang, "btn_clear"), id="btn-logs-clear", compact=True)
        yield RichLog(id="global-richlog", highlight=True, markup=False, wrap=True, auto_scroll=True)

    def on_mount(self) -> None:
        for msg, style in self._pending_logs:
            self._write_line(msg, style)
        self._pending_logs.clear()

    def focus_default(self) -> None:
        if self.is_mounted:
            self.query_one("#btn-logs-clear", Button).focus()

    def on_key(self, event: events.Key) -> None:
        if event.key == "up" and self.app.focused is self.query_one("#btn-logs-clear", Button):
            event.prevent_default()
            event.stop()
            self.post_message(FocusTabBarRequested())

    def set_language(self, lang: str) -> None:
        self._lang = lang
        if self.is_mounted:
            self.query_one("#logs-title", Static).update(tr(lang, "logs_title"))
            self.query_one("#btn-logs-clear", Button).label = tr(lang, "btn_clear")

    def _write_line(self, message: str, style: str = "white") -> None:
        log = self.query_one("#global-richlog", RichLog)
        ts = datetime.now().strftime("%H:%M:%S")
        log.write(Text.assemble((f"[{ts}] ", "dim"), (message, style)))

    def append_log(self, message: str, style: str = "white") -> None:
        if not self.is_mounted:
            self._pending_logs.append((message, style))
            return
        self._write_line(message, style)

    @on(Button.Pressed, "#btn-logs-clear")
    def _on_clear(self) -> None:
        self.query_one("#global-richlog", RichLog).clear()


class HelpView(VerticalScroll):
    """Minimalist help and shortcut reference view."""

    DEFAULT_CSS = """
    HelpView {
        height: 1fr;
        padding: 2 3;
        background: transparent;
    }
    .help-title {
        color: $primary;
        text-style: bold;
        margin-top: 1;
        margin-bottom: 0;
    }
    .help-body {
        color: $foreground 85%;
        background: $surface;
        border-left: solid $foreground 24%;
        padding: 1 2;
        margin-bottom: 1;
        height: auto;
    }
    """

    def __init__(self, lang: str = "tr") -> None:
        super().__init__()
        self._lang = lang

    def compose(self) -> ComposeResult:
        for idx in range(1, 6):
            yield Static(tr(self._lang, f"help_title_{idx}"), id=f"help-t{idx}", classes="help-title", markup=False)
            yield Static(tr(self._lang, f"help_body_{idx}"), id=f"help-b{idx}", classes="help-body", markup=False)

    def focus_default(self) -> None:
        self.focus()
        self.scroll_home(animate=False)
        self.call_after_refresh(self.scroll_home, animate=False)

    def on_key(self, event: events.Key) -> None:
        if event.key == "up" and self.scroll_offset.y <= 0:
            event.prevent_default()
            event.stop()
            self.post_message(FocusTabBarRequested())

    def set_language(self, lang: str) -> None:
        self._lang = lang
        if self.is_mounted:
            for idx in range(1, 6):
                self.query_one(f"#help-t{idx}", Static).update(tr(lang, f"help_title_{idx}"))
                self.query_one(f"#help-b{idx}", Static).update(tr(lang, f"help_body_{idx}"))


def _format_req_line(req: RequirementSpec, lang: str, *, include_status: bool = False) -> str:
    """Format a requirement spec with installed marker, size/estimate, and install hint."""
    mark = "✓" if req.installed else "✗"
    size_part = f" ({format_bytes(req.size_bytes, approx=req.size_estimated)})" if req.size_bytes is not None else ""
    hint = f" · {req.install_hint}" if req.install_hint else ""
    if include_status:
        status_word = tr(lang, "gh_req_already" if req.installed else "gh_req_missing")
        return f"  {mark} {req.name} [{req.kind}] — {status_word}{size_part}{hint}"
    hint_dash = f" — {req.install_hint}" if req.install_hint else ""
    return f"  {mark} {req.name} [{req.kind}]{size_part}{hint_dash}"


def _handle_modal_arrow_keys(
    modal: ModalScreen,
    event: events.Key,
    *,
    cancel_value: object = False,
    scroll_id: str | None = None,
) -> bool:
    """Handle Escape and Up/Down/Left/Right focus cycling across ModalScreen buttons."""
    if event.key == "escape":
        event.prevent_default()
        event.stop()
        modal.dismiss(cancel_value)
        return True
    if event.key not in ("up", "down", "left", "right"):
        return False
    btns = [b for b in modal.query("Button") if b.display and not b.disabled]
    if not btns:
        return False
    focused = modal.app.focused
    if focused in btns:
        idx = btns.index(focused)
        step = 1 if event.key in ("down", "right") else -1
        nxt = btns[(idx + step) % len(btns)]
    else:
        nxt = btns[0] if event.key in ("down", "right") else btns[-1]
    nxt.focus()
    if scroll_id:
        try:
            scroll = modal.query_one(scroll_id, VerticalScroll)
            if scroll in nxt.ancestors:
                scroll.scroll_to_widget(nxt, animate=False)
        except Exception:
            pass
    event.prevent_default()
    event.stop()
    return True


class ConfirmResetModal(ModalScreen[bool]):
    """Modal confirmation dialog before wiping apps/ runtime configs."""

    BINDINGS = [
        Binding("escape", "cancel", show=False),
        Binding("n", "cancel", show=False),
        Binding("y", "confirm", show=False),
    ]

    DEFAULT_CSS = """
    ConfirmResetModal {
        align: center middle;
        background: $background 80%;
    }
    #reset-modal-box {
        width: 60;
        height: auto;
        padding: 2 3;
        background: $surface;
        border: solid $error 65%;
    }
    #reset-modal-title {
        color: #ffffff;
        text-style: bold;
        margin-bottom: 1;
    }
    #reset-modal-body {
        color: $foreground 80%;
        margin-bottom: 2;
    }
    #reset-modal-actions {
        height: auto;
        align: right middle;
    }
    #reset-modal-actions > Button {
        height: 1;
        min-width: 10;
        margin-left: 1;
        border: none !important;
        padding: 0 2;
        background: $foreground 12%;
        color: #e8eaed;
    }
    #reset-modal-actions > Button:hover {
        background: $foreground 24%;
        color: #ffffff;
    }
    #btn-reset-confirm {
        background: $error 45%;
    }
    #btn-reset-confirm:hover {
        background: $error 75%;
    }
    """

    def __init__(self, lang: str = "tr") -> None:
        super().__init__()
        self._lang = lang

    def compose(self) -> ComposeResult:
        with Vertical(id="reset-modal-box"):
            yield Static(tr(self._lang, "modal_reset_title"), id="reset-modal-title")
            yield Static(tr(self._lang, "modal_reset_body"), id="reset-modal-body")
            with Horizontal(id="reset-modal-actions"):
                yield Button(tr(self._lang, "modal_cancel"), id="btn-reset-cancel", compact=True)
                yield Button(tr(self._lang, "modal_confirm"), id="btn-reset-confirm", compact=True)

    def on_mount(self) -> None:
        self.query_one("#btn-reset-cancel", Button).focus()

    def on_key(self, event: events.Key) -> None:
        _handle_modal_arrow_keys(self, event, cancel_value=False)

    @on(Button.Pressed, "#btn-reset-cancel")
    def action_cancel(self) -> None:
        self.dismiss(False)

    @on(Button.Pressed, "#btn-reset-confirm")
    def action_confirm(self) -> None:
        self.dismiss(True)


class KeyCaptureModal(ModalScreen[str | None]):
    """Modal that captures a single key combination to rebind a shortcut."""

    DEFAULT_CSS = """
    KeyCaptureModal {
        align: center middle;
        background: rgba(0, 0, 0, 0.72);
    }
    #key-modal-box {
        width: 56;
        height: auto;
        padding: 2 3;
        background: $surface;
        border: solid $primary 70%;
    }
    #key-modal-title {
        color: #ffffff;
        text-style: bold;
        margin-bottom: 1;
    }
    #key-modal-body {
        color: $foreground 85%;
        margin-bottom: 2;
    }
    #key-modal-actions {
        height: auto;
        align: right middle;
    }
    #btn-key-cancel {
        height: 1;
        min-width: 10;
        border: none !important;
        padding: 0 2;
        background: $foreground 14%;
        color: #ffffff;
    }
    #btn-key-cancel:hover {
        background: $foreground 26%;
    }
    """

    def __init__(self, action_label: str, lang: str = "tr") -> None:
        super().__init__()
        self._action_label = action_label
        self._lang = lang

    def compose(self) -> ComposeResult:
        with Vertical(id="key-modal-box"):
            yield Static(tr(self._lang, "modal_key_title"), id="key-modal-title")
            yield Static(
                tr(self._lang, "modal_key_body", action=self._action_label),
                id="key-modal-body",
            )
            with Horizontal(id="key-modal-actions"):
                yield Button(tr(self._lang, "modal_cancel"), id="btn-key-cancel", compact=True)

    @on(Button.Pressed, "#btn-key-cancel")
    def _cancel(self) -> None:
        self.dismiss(None)

    def on_key(self, event: events.Key) -> None:
        key = event.key
        event.prevent_default()
        event.stop()
        if key == "escape":
            self.dismiss(None)
            return
        if key in ("shift", "ctrl", "alt", "meta", "super"):
            return
        self.dismiss(key)


_KEY_ACTION_LABEL_MAP: tuple[tuple[str, str], ...] = (
    ("quit", "bind_quit"),
    ("new_tab", "bind_new_tab"),
    ("close_tab", "bind_close_tab"),
    ("prev_tab", "bind_prev_tab"),
    ("next_tab", "bind_next_tab"),
    ("open_settings", "bind_settings"),
    ("toggle_process", "bind_toggle_proc"),
    ("toggle_raw", "bind_raw"),
    ("refresh_apps", "bind_refresh"),
    ("fullscreen", "bind_fullscreen"),
    ("native_console", "bind_native"),
)


class SettingsView(VerticalScroll):
    """Minimalist arrow-key-friendly settings screen without dropdowns."""

    class LanguageChanged(Message):
        def __init__(self, lang: str) -> None:
            self.lang = lang
            super().__init__()

    class ThemeChanged(Message):
        def __init__(self, theme_id: str) -> None:
            self.theme_id = theme_id
            super().__init__()

    class TextStyleChanged(Message):
        def __init__(self, style_id: str) -> None:
            self.style_id = style_id
            super().__init__()

    class HomeLogoChanged(Message):
        def __init__(self, logo_id: str) -> None:
            self.logo_id = logo_id
            super().__init__()

    class PreferenceChanged(Message):
        def __init__(self, key: str, value: object) -> None:
            self.key = key
            self.value = value
            super().__init__()

    class KeybindingChanged(Message):
        def __init__(self, action: str, key: str) -> None:
            self.action = action
            self.key = key
            super().__init__()

    class ResetKeybindingsRequested(Message):
        pass

    class ResetConfigsRequested(Message):
        pass

    class ResetTuishiDefaultsRequested(Message):
        pass

    class OsOverrideChanged(Message):
        def __init__(self, os_override: str) -> None:
            self.os_override = os_override
            super().__init__()

    DEFAULT_CSS = """
    SettingsView {
        height: 1fr;
        padding: 1 3;
        background: transparent;
        scrollbar-size-vertical: 1;
    }
    .settings-title {
        color: #ffffff;
        text-style: bold;
        margin-bottom: 1;
    }
    .settings-section {
        color: $foreground 90%;
        text-style: bold;
        margin-top: 1;
    }
    .settings-label {
        color: $foreground 65%;
        margin-top: 1;
    }
    .settings-hint {
        color: $foreground 45%;
        margin-bottom: 1;
    }
    .opt-btn {
        width: 100%;
        min-width: 16;
        height: 1;
        padding: 0 2;
        margin-top: 0;
        border: none !important;
        content-align: left middle;
        text-align: left;
        background: transparent;
        color: $foreground 75%;
        text-style: none;
    }
    .opt-btn:hover, .opt-btn:focus {
        background: $foreground 12%;
        color: #ffffff;
    }
    .opt-btn.opt-active {
        color: #ffffff;
        text-style: bold;
        background: $foreground 8%;
    }
    #settings-style-search {
        height: 1;
        width: 100%;
        border: none !important;
        padding: 0 1;
        margin: 1 0;
        background: $foreground 8%;
        color: #ffffff;
    }
    #settings-style-search:focus {
        background: $foreground 14%;
    }
    #style-section-row {
        height: auto;
        width: 100%;
        align-vertical: top;
    }
    #style-left-col {
        width: 1fr;
        height: auto;
    }
    #style-no-results {
        color: $warning;
        padding: 0 2;
        height: auto;
    }
    #style-preview-box {
        width: 44;
        height: auto;
        padding: 1 2;
        margin: 1 0 0 2;
        background: $surface;
        border: solid $foreground 20%;
    }
    #btn-reset-tuishi-defaults {
        height: 1;
        min-width: 28;
        padding: 0 2;
        margin-top: 1;
        border: none !important;
        background: $primary 50%;
        color: #ffffff;
    }
    #btn-reset-tuishi-defaults:hover, #btn-reset-tuishi-defaults:focus {
        background: $primary 80%;
        text-style: bold;
    }
    #settings-defaults-status {
        margin-top: 1;
        color: $success;
        height: auto;
    }
    #btn-reset-keys {
        height: 1;
        min-width: 22;
        padding: 0 2;
        margin-top: 1;
        border: none !important;
        background: $foreground 14%;
        color: #ffffff;
    }
    #btn-reset-keys:hover, #btn-reset-keys:focus {
        background: $foreground 26%;
    }
    #btn-reset-configs {
        height: 1;
        min-width: 24;
        padding: 0 2;
        margin-top: 1;
        border: none !important;
        background: $error 45%;
        color: #ffffff;
    }
    #btn-reset-configs:hover, #btn-reset-configs:focus {
        background: $error 75%;
    }
    #settings-reset-status {
        margin-top: 1;
        color: $success;
        height: auto;
    }
    #btn-os-redetect {
        height: 1;
        min-width: 24;
        padding: 0 2;
        margin-top: 1;
        border: none !important;
        background: $foreground 14%;
        color: #ffffff;
    }
    #btn-os-redetect:hover, #btn-os-redetect:focus {
        background: $primary 55%;
    }
    #settings-os-status {
        margin-top: 1;
        color: $foreground 80%;
        height: auto;
    }
    #settings-disk-box {
        height: auto;
        width: 100%;
        padding: 1 2;
        margin-top: 1;
        margin-bottom: 1;
        background: $surface;
        border: none;
        border-left: solid $primary 65%;
        color: #e8eaed;
    }
    #settings-disk-box:focus {
        border-left: outer #ffffff;
    }
    .settings-rule {
        color: $foreground 18%;
        margin: 1 0;
    }
    """

    def __init__(self, current_settings: dict) -> None:
        super().__init__()
        self._settings = dict(current_settings)
        self._lang = str(self._settings.get("language", "en"))
        if self._lang not in ("tr", "en"):
            self._lang = "en"
        self._cur_theme = str(self._settings.get("theme", "tuishi-private"))
        if self._cur_theme not in TUISHI_THEMES:
            self._cur_theme = "tuishi-private"
        self._cur_style = str(self._settings.get("text_style", "modern-clean"))
        if self._cur_style not in TEXT_STYLE_PRESETS:
            self._cur_style = "modern-clean"
        self._cur_logo = str(self._settings.get("home_logo", "tuishi-anim"))
        if self._cur_logo not in HOME_LOGO_MODES:
            self._cur_logo = "tuishi-anim"
        self._cur_launch = str(self._settings.get("default_launch_mode", "embedded"))
        if self._cur_launch not in ("embedded", "fullscreen"):
            self._cur_launch = "embedded"
        self._show_welcome = bool(self._settings.get("show_welcome", True))
        self._keybindings: dict[str, str] = dict(DEFAULT_KEYBINDINGS)
        raw_kb = self._settings.get("keybindings")
        if isinstance(raw_kb, dict):
            for k, v in raw_kb.items():
                if k in self._keybindings and isinstance(v, str) and v.strip():
                    self._keybindings[k] = v.strip().lower()
        self._disk_breakdown: DiskBreakdown | None = None
        self._os_targets: list[str] = list_os_targets()
        self._host_os: str = detect_host_os()
        ov = str(self._settings.get("os_override", "auto")).strip().lower()
        self._cur_os_override: str = ov if ov in ("auto", *self._os_targets) else "auto"

    def _opt_text(self, selected: bool, text: str) -> str:
        return f"{'●' if selected else '○'} {text}"

    def _key_btn_text(self, action: str, label_key: str) -> Text:
        key_val = self._keybindings.get(action, DEFAULT_KEYBINDINGS.get(action, ""))
        return Text.assemble(
            ("  ", ""),
            (f"{tr(self._lang, label_key):<20} ", "#e8eaed"),
            (f"[{key_val}]", "bold #ff9e44"),
        )

    def compose(self) -> ComposeResult:
        yield Static(tr(self._lang, "settings_title"), id="settings-title", classes="settings-title")
        yield Rule(classes="settings-rule")

        yield Static(tr(self._lang, "settings_sec_appearance"), id="sec-appearance", classes="settings-section")

        # 1. Language vertical list (no dropdown)
        yield Label(tr(self._lang, "settings_lbl_lang"), id="lbl-lang", classes="settings-label")
        yield Button(
            self._opt_text(self._lang == "tr", tr(self._lang, "lang_opt_tr")),
            id="opt-lang-tr",
            compact=True,
            classes="opt-btn" + (" opt-active" if self._lang == "tr" else ""),
        )
        yield Button(
            self._opt_text(self._lang == "en", tr(self._lang, "lang_opt_en")),
            id="opt-lang-en",
            compact=True,
            classes="opt-btn" + (" opt-active" if self._lang == "en" else ""),
        )

        # 2. Color palette vertical list (no dropdown)
        yield Label(tr(self._lang, "settings_lbl_theme"), id="lbl-theme", classes="settings-label")
        for tid in TUISHI_THEMES:
            active = tid == self._cur_theme
            yield Button(
                self._opt_text(active, theme_label(tid, self._lang)),
                id=f"opt-theme-{tid}",
                compact=True,
                classes="opt-btn" + (" opt-active" if active else ""),
            )

        # 3. Font / text style vertical list + Search bar (left) + compact preview (right)
        yield Label(tr(self._lang, "settings_lbl_style"), id="lbl-style", classes="settings-label")
        with Horizontal(id="style-section-row"):
            with Vertical(id="style-left-col"):
                yield Input(placeholder=tr(self._lang, "style_search_ph"), id="settings-style-search")
                for sid in TEXT_STYLE_PRESETS:
                    active = sid == self._cur_style
                    yield Button(
                        self._opt_text(active, style_label(sid, self._lang)),
                        id=f"opt-style-{sid}",
                        compact=True,
                        classes="opt-btn" + (" opt-active" if active else ""),
                    )
                no_res = Static(tr(self._lang, "style_no_results"), id="style-no-results")
                no_res.display = False
                yield no_res
            yield Static(tr(self._lang, "settings_preview"), id="style-preview-box")

        yield Label(tr(self._lang, "settings_lbl_logo"), id="lbl-logo", classes="settings-label")
        for lid in HOME_LOGO_MODES:
            active = lid == self._cur_logo
            yield Button(
                self._opt_text(active, tr(self._lang, f"logo_opt_{lid}")),
                id=f"opt-logo-{lid}",
                compact=True,
                classes="opt-btn" + (" opt-active" if active else ""),
            )
        yield Button(tr(self._lang, "btn_reset_tuishi_defaults"), id="btn-reset-tuishi-defaults", compact=True)
        yield Static("", id="settings-defaults-status")

        yield Rule(classes="settings-rule")
        yield Static(tr(self._lang, "settings_sec_launch"), id="sec-launch", classes="settings-section")
        yield Label(tr(self._lang, "settings_lbl_launch_mode"), id="lbl-launch-mode", classes="settings-label")
        yield Button(
            self._opt_text(self._cur_launch == "embedded", tr(self._lang, "launch_opt_embedded")),
            id="opt-launch-embedded",
            compact=True,
            classes="opt-btn" + (" opt-active" if self._cur_launch == "embedded" else ""),
        )
        yield Button(
            self._opt_text(self._cur_launch == "fullscreen", tr(self._lang, "launch_opt_fullscreen")),
            id="opt-launch-fullscreen",
            compact=True,
            classes="opt-btn" + (" opt-active" if self._cur_launch == "fullscreen" else ""),
        )
        yield Button(
            tr(self._lang, "settings_welcome_on" if self._show_welcome else "settings_welcome_off"),
            id="opt-welcome-toggle",
            compact=True,
            classes="opt-btn" + (" opt-active" if self._show_welcome else ""),
        )

        yield Rule(classes="settings-rule")
        yield Static(tr(self._lang, "settings_sec_os"), id="sec-os", classes="settings-section")
        yield Label(tr(self._lang, "settings_lbl_os"), id="lbl-os-mode", classes="settings-label")
        yield Button(
            self._opt_text(self._cur_os_override == "auto", tr(self._lang, "os_opt_auto", host=self._host_os)),
            id="opt-os-auto",
            compact=True,
            classes="opt-btn" + (" opt-active" if self._cur_os_override == "auto" else ""),
        )
        for os_name in self._os_targets:
            active = self._cur_os_override == os_name
            yield Button(
                self._opt_text(active, os_name),
                id=f"opt-os-{os_name}",
                compact=True,
                classes="opt-btn" + (" opt-active" if active else ""),
            )
        yield Button(tr(self._lang, "os_btn_redetect"), id="btn-os-redetect", compact=True)
        yield Static("", id="settings-os-status")

        yield Rule(classes="settings-rule")
        yield Static(tr(self._lang, "settings_sec_keys"), id="sec-keys", classes="settings-section")
        for action, label_key in _KEY_ACTION_LABEL_MAP:
            yield Button(
                self._key_btn_text(action, label_key),
                id=f"opt-key-{action}",
                compact=True,
                classes="opt-btn",
            )
        yield Button(tr(self._lang, "btn_reset_keys"), id="btn-reset-keys", compact=True)

        yield Rule(classes="settings-rule")
        yield Static(tr(self._lang, "settings_sec_configs"), id="sec-configs", classes="settings-section")
        yield Static(tr(self._lang, "settings_hint_configs"), id="hint-configs", classes="settings-hint")
        yield Button(tr(self._lang, "btn_reset_configs"), id="btn-reset-configs", compact=True)
        yield Static("", id="settings-reset-status")

        yield Rule(classes="settings-rule")
        yield Static(tr(self._lang, "settings_sec_disk"), id="sec-disk", classes="settings-section")
        yield Static(tr(self._lang, "settings_hint_disk"), id="hint-disk", classes="settings-hint")
        yield Static(tr(self._lang, "disk_loading"), id="settings-disk-box")

    def on_mount(self) -> None:
        self.query_one("#settings-disk-box", Static).can_focus = True
        self.call_after_refresh(self.focus_default)
        self.call_after_refresh(self.refresh_disk_usage)

    def refresh_disk_usage(self) -> None:
        if not self.is_mounted:
            return
        app = self.app

        def _worker() -> None:
            bd = collect_disk_usage()
            if self.is_mounted:
                try:
                    app.call_from_thread(self._apply_disk_breakdown, bd)
                except RuntimeError:
                    pass

        threading.Thread(target=_worker, daemon=True, name="tuishi-disk-usage").start()

    def _apply_disk_breakdown(self, bd: DiskBreakdown) -> None:
        self._disk_breakdown = bd
        self._render_disk_box()

    def _render_disk_box(self) -> None:
        if not self.is_mounted:
            return
        box = self.query_one("#settings-disk-box", Static)
        lang = self._lang
        bd = self._disk_breakdown
        if bd is None:
            box.update(tr(lang, "disk_loading"))
            return

        total = max(1, bd.total_bytes)
        bar_w = 34
        segments = [
            (bd.tuishi_core_bytes, "#d8c7a3"),
            (bd.tuishi_apps_bytes, "#58a6ff"),
            (bd.external_apps_bytes, "#7ee787"),
            (bd.requirements_bytes, "#ff9e44"),
            (bd.backup_cache_bytes, "#bc8cff"),
        ]
        bar = Text()
        used_chars = 0
        for val, color in segments:
            if val <= 0:
                continue
            w = max(1 if val > 0 else 0, round((val / total) * bar_w))
            if used_chars + w > bar_w:
                w = max(0, bar_w - used_chars)
            if w > 0:
                bar.append("█" * w, style=color)
                used_chars += w
        if used_chars < bar_w:
            bar.append("░" * (bar_w - used_chars), style="#3a3d45")

        out = Text()
        out.append("  ")
        out.append_text(bar)
        out.append(f"   {format_bytes(bd.total_bytes)}\n\n", style="bold #ffffff")

        def _row(dot_color: str, label: str, detail: str, size_val: int) -> None:
            pct = (size_val / total) * 100.0 if bd.total_bytes > 0 else 0.0
            out.append("  ● ", style=dot_color)
            out.append(f"{label:<36}", style="#e8eaed")
            out.append(f"{detail:<18}", style="#9aa0a6")
            out.append(f"{format_bytes(size_val):>10}", style="bold #ffffff")
            out.append(f"  ({pct:4.1f}%)\n", style="#7c828d")

        _row("#d8c7a3", tr(lang, "disk_core"), "", bd.tuishi_core_bytes)
        _row("#58a6ff", tr(lang, "disk_tuishi_apps"), f"{bd.tuishi_apps_count} {tr(lang, 'disk_apps_unit')}", bd.tuishi_apps_bytes)
        _row("#7ee787", tr(lang, "disk_external_apps"), f"{bd.external_apps_count} {tr(lang, 'disk_apps_unit')}", bd.external_apps_bytes)
        _row("#ff9e44", tr(lang, "disk_reqs"), f"{bd.tracked_deps_count} {tr(lang, 'disk_reqs_unit')}", bd.requirements_bytes)
        if bd.backup_cache_bytes > 0:
            _row("#bc8cff", tr(lang, "disk_backups"), "", bd.backup_cache_bytes)

        out.append("  " + "─" * 74 + "\n", style="#3e424c")
        out.append(f"  {tr(lang, 'disk_total'):<56}", style="bold #ffffff")
        out.append(f"{format_bytes(bd.total_bytes):>10}\n", style="bold #7ee787")

        if bd.top_apps:
            top_str = "  ·  ".join(f"{name}: {format_bytes(sz)}" for name, sz in bd.top_apps)
            out.append(f"\n  {tr(lang, 'disk_top_apps')}: ", style="#9aa0a6")
            out.append(top_str, style="#e8eaed")

        box.update(out)

    def focus_default(self) -> None:
        if self.is_mounted:
            self.query_one("#opt-lang-tr", Button).focus()
            self.scroll_home(animate=False)
            self.call_after_refresh(self.scroll_home, animate=False)

    def _nav_controls(self) -> list:
        controls = []
        for w in self.query("Button, #settings-style-search, #settings-disk-box"):
            if w.display:
                controls.append(w)
        return controls

    def on_key(self, event: events.Key) -> None:
        controls = self._nav_controls()
        if not controls:
            return
        focused = self.app.focused
        if focused not in controls:
            if focused is None or focused is self or self in getattr(focused, "ancestors", ()):
                if event.key == "down":
                    event.prevent_default()
                    event.stop()
                    controls[0].focus()
                    self.scroll_to_widget(controls[0], animate=False)
                elif event.key == "up":
                    event.prevent_default()
                    event.stop()
                    self.post_message(FocusTabBarRequested())
            return
        idx = controls.index(focused)
        if event.key == "up":
            event.prevent_default()
            event.stop()
            if idx == 0:
                self.post_message(FocusTabBarRequested())
            else:
                target = controls[idx - 1]
                target.focus()
                self.scroll_to_widget(target, animate=False)
        elif event.key == "down":
            event.prevent_default()
            event.stop()
            if idx + 1 < len(controls):
                target = controls[idx + 1]
                target.focus()
                self.scroll_to_widget(target, animate=False)

    def _refresh_option_labels(self) -> None:
        if not self.is_mounted:
            return
        lang = self._lang
        btn_tr = self.query_one("#opt-lang-tr", Button)
        btn_en = self.query_one("#opt-lang-en", Button)
        btn_tr.label = self._opt_text(lang == "tr", tr(lang, "lang_opt_tr"))
        btn_en.label = self._opt_text(lang == "en", tr(lang, "lang_opt_en"))
        btn_tr.set_class(lang == "tr", "opt-active")
        btn_en.set_class(lang == "en", "opt-active")

        for tid in TUISHI_THEMES:
            btn = self.query_one(f"#opt-theme-{tid}", Button)
            active = tid == self._cur_theme
            btn.label = self._opt_text(active, theme_label(tid, lang))
            btn.set_class(active, "opt-active")

        for sid in TEXT_STYLE_PRESETS:
            btn = self.query_one(f"#opt-style-{sid}", Button)
            active = sid == self._cur_style
            btn.label = self._opt_text(active, style_label(sid, lang))
            btn.set_class(active, "opt-active")

        for lid in HOME_LOGO_MODES:
            btn = self.query_one(f"#opt-logo-{lid}", Button)
            active = lid == self._cur_logo
            btn.label = self._opt_text(active, tr(lang, f"logo_opt_{lid}"))
            btn.set_class(active, "opt-active")

        emb = self.query_one("#opt-launch-embedded", Button)
        fs = self.query_one("#opt-launch-fullscreen", Button)
        emb.label = self._opt_text(self._cur_launch == "embedded", tr(lang, "launch_opt_embedded"))
        fs.label = self._opt_text(self._cur_launch == "fullscreen", tr(lang, "launch_opt_fullscreen"))
        emb.set_class(self._cur_launch == "embedded", "opt-active")
        fs.set_class(self._cur_launch == "fullscreen", "opt-active")

        wbtn = self.query_one("#opt-welcome-toggle", Button)
        wbtn.label = tr(lang, "settings_welcome_on" if self._show_welcome else "settings_welcome_off")
        wbtn.set_class(self._show_welcome, "opt-active")

        o_auto = self.query_one("#opt-os-auto", Button)
        o_auto.label = self._opt_text(
            self._cur_os_override == "auto", tr(lang, "os_opt_auto", host=self._host_os)
        )
        o_auto.set_class(self._cur_os_override == "auto", "opt-active")
        for os_name in self._os_targets:
            ob = self.query_one(f"#opt-os-{os_name}", Button)
            active = self._cur_os_override == os_name
            ob.label = self._opt_text(active, os_name)
            ob.set_class(active, "opt-active")

        for action, label_key in _KEY_ACTION_LABEL_MAP:
            kbtn = self.query_one(f"#opt-key-{action}", Button)
            kbtn.label = self._key_btn_text(action, label_key)

    def update_keybindings(self, keybindings: dict[str, str]) -> None:
        self._keybindings.update(keybindings)
        self._refresh_option_labels()

    def set_language(self, lang: str) -> None:
        self._lang = lang
        if not self.is_mounted:
            return
        self.query_one("#settings-title", Static).update(tr(lang, "settings_title"))
        self.query_one("#sec-appearance", Static).update(tr(lang, "settings_sec_appearance"))
        self.query_one("#lbl-lang", Label).update(tr(lang, "settings_lbl_lang"))
        self.query_one("#lbl-theme", Label).update(tr(lang, "settings_lbl_theme"))
        self.query_one("#lbl-style", Label).update(tr(lang, "settings_lbl_style"))
        self.query_one("#settings-style-search", Input).placeholder = tr(lang, "style_search_ph")
        self.query_one("#style-no-results", Static).update(tr(lang, "style_no_results"))
        self.query_one("#style-preview-box", Static).update(tr(lang, "settings_preview"))
        self.query_one("#lbl-logo", Label).update(tr(lang, "settings_lbl_logo"))
        self.query_one("#btn-reset-tuishi-defaults", Button).label = tr(lang, "btn_reset_tuishi_defaults")
        self.query_one("#sec-launch", Static).update(tr(lang, "settings_sec_launch"))
        self.query_one("#lbl-launch-mode", Label).update(tr(lang, "settings_lbl_launch_mode"))
        self.query_one("#sec-os", Static).update(tr(lang, "settings_sec_os"))
        self.query_one("#lbl-os-mode", Label).update(tr(lang, "settings_lbl_os"))
        self.query_one("#btn-os-redetect", Button).label = tr(lang, "os_btn_redetect")
        self.query_one("#sec-keys", Static).update(tr(lang, "settings_sec_keys"))
        self.query_one("#btn-reset-keys", Button).label = tr(lang, "btn_reset_keys")
        self.query_one("#sec-configs", Static).update(tr(lang, "settings_sec_configs"))
        self.query_one("#hint-configs", Static).update(tr(lang, "settings_hint_configs"))
        self.query_one("#btn-reset-configs", Button).label = tr(lang, "btn_reset_configs")
        self.query_one("#sec-disk", Static).update(tr(lang, "settings_sec_disk"))
        self.query_one("#hint-disk", Static).update(tr(lang, "settings_hint_disk"))
        self._render_disk_box()
        self._refresh_option_labels()

    @on(Input.Changed, "#settings-style-search")
    def _on_style_search(self, event: Input.Changed) -> None:
        q = event.value.strip().lower()
        matches = 0
        for sid in TEXT_STYLE_PRESETS:
            btn = self.query_one(f"#opt-style-{sid}", Button)
            label = style_label(sid, self._lang).lower()
            visible = (not q) or (q in sid.lower()) or (q in label)
            btn.display = visible
            if visible:
                matches += 1
        self.query_one("#style-no-results", Static).display = matches == 0

    @on(Button.Pressed)
    def _on_button(self, event: Button.Pressed) -> None:
        bid = event.button.id or ""
        if bid == "opt-lang-tr":
            if self._lang != "tr":
                self._lang = "tr"
                self.post_message(self.LanguageChanged("tr"))
        elif bid == "opt-lang-en":
            if self._lang != "en":
                self._lang = "en"
                self.post_message(self.LanguageChanged("en"))
        elif bid.startswith("opt-theme-"):
            tid = bid.removeprefix("opt-theme-")
            self._cur_theme = tid
            self._refresh_option_labels()
            self.post_message(self.ThemeChanged(tid))
        elif bid.startswith("opt-style-"):
            sid = bid.removeprefix("opt-style-")
            self._cur_style = sid
            self._refresh_option_labels()
            self.post_message(self.TextStyleChanged(sid))
        elif bid.startswith("opt-logo-"):
            lid = bid.removeprefix("opt-logo-")
            self._cur_logo = lid
            self._refresh_option_labels()
            self.post_message(self.HomeLogoChanged(lid))
        elif bid == "opt-launch-embedded":
            self._cur_launch = "embedded"
            self._refresh_option_labels()
            self.post_message(self.PreferenceChanged("default_launch_mode", "embedded"))
        elif bid == "opt-launch-fullscreen":
            self._cur_launch = "fullscreen"
            self._refresh_option_labels()
            self.post_message(self.PreferenceChanged("default_launch_mode", "fullscreen"))
        elif bid == "opt-welcome-toggle":
            self._show_welcome = not self._show_welcome
            self._refresh_option_labels()
            self.post_message(self.PreferenceChanged("show_welcome", self._show_welcome))
        elif bid == "opt-os-auto":
            self._cur_os_override = "auto"
            self._host_os = detect_host_os()
            self._refresh_option_labels()
            self.post_message(self.OsOverrideChanged("auto"))
            self.query_one("#settings-os-status", Static).update(
                tr(self._lang, "os_redetect_status", host=self._host_os, active=self._host_os)
            )
        elif bid.startswith("opt-os-"):
            chosen_os = bid.removeprefix("opt-os-")
            if chosen_os in self._os_targets:
                self._cur_os_override = chosen_os
                self._refresh_option_labels()
                self.post_message(self.OsOverrideChanged(chosen_os))
                self.query_one("#settings-os-status", Static).update(
                    tr(self._lang, "os_redetect_status", host=self._host_os, active=chosen_os)
                )
        elif bid == "btn-os-redetect":
            self._host_os = detect_host_os()
            self._refresh_option_labels()
            active = self._host_os if self._cur_os_override == "auto" else self._cur_os_override
            self.query_one("#settings-os-status", Static).update(
                tr(self._lang, "os_redetect_status", host=self._host_os, active=active)
            )
            if self._cur_os_override == "auto":
                self.post_message(self.OsOverrideChanged("auto"))
        elif bid.startswith("opt-key-"):
            action = bid.removeprefix("opt-key-")
            label_key = dict(_KEY_ACTION_LABEL_MAP).get(action, "bind_quit")
            def _picked(new_key: str | None) -> None:
                if not new_key:
                    return
                self._keybindings[action] = new_key
                self._refresh_option_labels()
                self.post_message(self.KeybindingChanged(action, new_key))
            self.app.push_screen(KeyCaptureModal(tr(self._lang, label_key), self._lang), callback=_picked)
        elif bid == "btn-reset-keys":
            self._keybindings = dict(DEFAULT_KEYBINDINGS)
            self._refresh_option_labels()
            self.post_message(self.ResetKeybindingsRequested())
        elif bid == "btn-reset-tuishi-defaults":
            self.post_message(self.ResetTuishiDefaultsRequested())
        elif bid == "btn-reset-configs":
            self.post_message(self.ResetConfigsRequested())

    def apply_settings_state(self, new_settings: dict) -> None:
        """Synchronize all UI controls in SettingsView after restoring platform defaults."""
        self._settings = dict(new_settings)
        self._cur_theme = str(new_settings.get("theme", "tuishi-private"))
        self._cur_style = str(new_settings.get("text_style", "modern-clean"))
        self._cur_logo = str(new_settings.get("home_logo", "tuishi-anim"))
        self._cur_launch = str(new_settings.get("default_launch_mode", "embedded"))
        self._show_welcome = bool(new_settings.get("show_welcome", True))
        self._host_os = detect_host_os()
        self._cur_os_override = str(new_settings.get("os_override", "auto")).strip().lower() or "auto"
        self._keybindings = dict(DEFAULT_KEYBINDINGS)
        self.set_language(str(new_settings.get("language", "en")))
        if self.is_mounted:
            self.query_one("#settings-defaults-status", Static).update(
                tr(self._lang, "defaults_restored_fmt")
            )

    def show_reset_report(self, report: ResetReport) -> None:
        status = self.query_one("#settings-reset-status", Static)
        status.update(
            tr(
                self._lang,
                "reset_done_fmt",
                apps=report.apps_scanned,
                dirs=report.dirs_cleaned,
                files=report.files_restored,
            )
        )


class InstallAppReqButton(Button):
    """Per-app requirement download trigger holding its AppScanResult."""

    def __init__(self, label: str, scan_result: AppScanResult, *, compact: bool = True, classes: str = "") -> None:
        super().__init__(label, compact=compact, classes=classes)
        self.scan_result = scan_result


class ScanCard(Vertical):
    """Focusable scanned-app card for smooth arrow-key navigation."""

    can_focus = True


_SCAN_SPINNER_FRAMES: tuple[str, ...] = ("⠋", "⠙", "⠹", "⠸", "⠼", "⠴", "⠦", "⠧", "⠇", "⠏")


class ScanView(Vertical):
    """App requirement scanner + per-app / bulk downloader with automatic PATH wiring."""

    class ToggleFullscreenRequested(Message):
        pass

    class RequirementsInstalled(Message):
        pass

    DEFAULT_CSS = """
    ScanView {
        height: 1fr;
        padding: 1 2 0 2;
        background: transparent;
    }
    ScanView.scan-fullscreen {
        padding: 0 1;
    }
    #scan-header-row {
        height: 1;
        width: 100%;
        margin-bottom: 1;
    }
    #scan-title {
        width: 1fr;
        color: #ffffff;
        text-style: bold;
    }
    #scan-header-row > Button {
        height: 1;
        min-width: 10;
        border: none !important;
        padding: 0 2;
        margin-left: 1;
        background: $foreground 14%;
        color: #ffffff;
    }
    #scan-header-row > Button:hover, #scan-header-row > Button:focus {
        background: $primary 55%;
        color: #ffffff;
        text-style: bold;
    }
    #scan-summary-box {
        height: auto;
        padding: 0 1;
        margin-bottom: 1;
        background: $surface;
        border: none;
        border-left: solid $primary 55%;
        color: #e8eaed;
    }
    #scan-results-scroll {
        height: 1fr;
        background: transparent;
        scrollbar-size-vertical: 1;
    }
    .scan-card {
        height: auto;
        padding: 0 1;
        margin-bottom: 1;
        background: $surface;
        border: none;
        border-left: solid $foreground 24%;
    }
    .scan-card:focus {
        background: $foreground 12%;
        border-left: outer #ffffff;
    }
    .scan-card-hdr {
        height: 1;
        width: 100%;
    }
    .scan-card-title {
        width: 1fr;
        color: #ffffff;
        text-style: bold;
    }
    .scan-dl-btn {
        height: 1;
        min-width: 16;
        border: none !important;
        padding: 0 2;
        background: $primary 45%;
        color: #ffffff;
    }
    .scan-dl-btn:hover, .scan-dl-btn:focus {
        background: $primary 75%;
    }
    .scan-card-meta {
        color: $foreground 75%;
        height: auto;
    }
    .scan-card-reqs {
        color: $foreground 88%;
        margin-top: 0;
        height: auto;
    }
    #scan-log {
        height: 5;
        margin-top: 1;
        background: #0d0e11;
        border: solid $foreground 20%;
        padding: 0 1;
    }
    """

    def __init__(
        self,
        tuishi_apps: list[AppEntry],
        os_apps: list[AppEntry],
        lang: str = "tr",
        on_global_log: Callable[[str, str], None] | None = None,
        keybindings: dict[str, str] | None = None,
    ) -> None:
        super().__init__()
        self._tuishi_apps = list(tuishi_apps)
        self._os_apps = list(os_apps)
        self._lang = lang
        self._on_global_log = on_global_log
        self._keybindings: dict[str, str] = dict(DEFAULT_KEYBINDINGS)
        if keybindings:
            self._keybindings.update(keybindings)
        self._results: list[AppScanResult] = []
        self._busy = False
        self._fullscreen = False
        self._has_install_logs = False
        self._spinner_timer = None
        self._spinner_idx = 0
        self._spinner_msg = ""
        self._spin_started_at = 0.0
        self._scan_done = 0
        self._scan_total = 0
        self._scan_phase = "idle"
        self._cards_dirty = False
        self._last_cards_render = 0.0
        self._scan_stop_event: threading.Event | None = None
        self._meta_stop_event: threading.Event | None = None
        self._meta_busy = False
        self._loaded_from_cache_ts: float = 0.0

    def _fs_btn_label(self, enabled: bool | None = None) -> Text:
        is_fs = self._fullscreen if enabled is None else enabled
        txt = tr(self._lang, "scan_btn_fs_exit" if is_fs else "scan_btn_fs")
        k = self._keybindings.get("fullscreen", DEFAULT_KEYBINDINGS["fullscreen"])
        if not k:
            return Text(txt, style="#e8eaed")
        return Text.assemble((k, "bold #ff9e44"), (" ", ""), (txt, "#e8eaed"))

    def _start_spinner(self, message: str) -> None:
        import time as _time
        self._spinner_msg = message
        self._spinner_idx = 0
        self._spin_started_at = _time.monotonic()
        self._tick_spinner()
        if self._spinner_timer is None:
            self._spinner_timer = self.set_interval(0.1, self._tick_spinner)

    def _stop_spinner(self) -> None:
        if self._spinner_timer is not None:
            self._spinner_timer.stop()
            self._spinner_timer = None

    def _tick_spinner(self) -> None:
        import time as _time
        if not self._busy:
            return
        frame = _SCAN_SPINNER_FRAMES[self._spinner_idx % len(_SCAN_SPINNER_FRAMES)]
        self._spinner_idx += 1
        elapsed = max(0.0, _time.monotonic() - self._spin_started_at)
        try:
            self.query_one("#scan-summary-box", Static).update(
                f"{frame} {self._spinner_msg}  ({elapsed:.1f}s)"
            )
        except Exception:
            pass

    def compose(self) -> ComposeResult:
        with Horizontal(id="scan-header-row"):
            yield Static(tr(self._lang, "scan_title"), id="scan-title")
            yield Button(tr(self._lang, "scan_btn_rescan"), id="btn-scan-rescan", compact=True)
            yield Button(tr(self._lang, "scan_btn_bulk"), id="btn-scan-bulk", compact=True)
            yield Button(self._fs_btn_label(False), id="btn-scan-fullscreen", compact=True)
        yield Static(f"{_SCAN_SPINNER_FRAMES[0]} {tr(self._lang, 'scan_scanning')}", id="scan-summary-box")
        yield VerticalScroll(id="scan-results-scroll")
        log = RichLog(id="scan-log", highlight=True, markup=False, wrap=True, max_lines=400)
        log.display = False
        yield log

    def on_mount(self) -> None:
        self.call_after_refresh(self.run_scan)

    def on_unmount(self) -> None:
        if self._scan_stop_event is not None:
            self._scan_stop_event.set()
        if self._meta_stop_event is not None:
            self._meta_stop_event.set()
        self._stop_spinner()

    def focus_default(self) -> None:
        if self.is_mounted:
            self.query_one("#btn-scan-rescan", Button).focus()

    def set_fullscreen_chrome(self, enabled: bool) -> None:
        self._fullscreen = enabled
        self.set_class(enabled, "scan-fullscreen")
        if not self.is_mounted:
            return
        self.query_one("#scan-summary-box", Static).display = not enabled
        self.query_one("#scan-log", RichLog).display = (not enabled) and self._has_install_logs
        self.query_one("#btn-scan-fullscreen", Button).label = self._fs_btn_label(enabled)

    def update_keybindings(self, keybindings: dict[str, str]) -> None:
        self._keybindings.update(keybindings)
        if self.is_mounted:
            self.query_one("#btn-scan-fullscreen", Button).label = self._fs_btn_label()

    def on_key(self, event: events.Key) -> None:
        header_btns = [
            self.query_one("#btn-scan-rescan", Button),
            self.query_one("#btn-scan-bulk", Button),
            self.query_one("#btn-scan-fullscreen", Button),
        ]
        focused = self.app.focused
        scroll = self.query_one("#scan-results-scroll", VerticalScroll)
        cards = list(scroll.query(ScanCard))

        if focused in header_btns:
            idx = header_btns.index(focused)
            if event.key == "up":
                event.prevent_default()
                event.stop()
                self.post_message(FocusTabBarRequested())
            elif event.key == "left":
                event.prevent_default()
                event.stop()
                header_btns[(idx - 1) % len(header_btns)].focus()
            elif event.key == "right":
                event.prevent_default()
                event.stop()
                header_btns[(idx + 1) % len(header_btns)].focus()
            elif event.key == "down" and cards:
                event.prevent_default()
                event.stop()
                cards[0].focus()
                scroll.scroll_to_widget(cards[0], animate=False)
            return

        if isinstance(focused, (ScanCard, InstallAppReqButton)):
            cur_card = (
                focused
                if isinstance(focused, ScanCard)
                else next((a for a in focused.ancestors if isinstance(a, ScanCard)), None)
            )
            if cur_card is None or cur_card not in cards:
                return
            cidx = cards.index(cur_card)
            if event.key == "up":
                event.prevent_default()
                event.stop()
                if cidx == 0:
                    header_btns[0].focus()
                else:
                    target = cards[cidx - 1]
                    target.focus()
                    scroll.scroll_to_widget(target, animate=False)
            elif event.key == "down":
                event.prevent_default()
                event.stop()
                if cidx + 1 < len(cards):
                    target = cards[cidx + 1]
                    target.focus()
                    scroll.scroll_to_widget(target, animate=False)
            elif event.key == "right" and isinstance(focused, ScanCard):
                btns = list(cur_card.query(InstallAppReqButton))
                if btns:
                    event.prevent_default()
                    event.stop()
                    btns[0].focus()
            elif event.key == "left" and isinstance(focused, InstallAppReqButton):
                event.prevent_default()
                event.stop()
                cur_card.focus()

    def set_apps(self, tuishi_apps: list[AppEntry], os_apps: list[AppEntry]) -> None:
        self._tuishi_apps = list(tuishi_apps)
        self._os_apps = list(os_apps)
        if self.is_mounted and not self._busy:
            self.run_scan()

    def set_language(self, lang: str) -> None:
        self._lang = lang
        if not self.is_mounted:
            return
        self.query_one("#scan-title", Static).update(tr(lang, "scan_title"))
        self.query_one("#btn-scan-rescan", Button).label = tr(lang, "scan_btn_rescan")
        self.query_one("#btn-scan-bulk", Button).label = tr(lang, "scan_btn_bulk")
        self.query_one("#btn-scan-fullscreen", Button).label = self._fs_btn_label()
        if self._busy:
            self._spinner_msg = tr(lang, "scan_scanning")
        else:
            self._render_results()

    def _log_line(self, text: str, *, show_log_box: bool = False) -> None:
        if self.is_mounted:
            log = self.query_one("#scan-log", RichLog)
            if show_log_box:
                self._has_install_logs = True
                if not self._fullscreen:
                    log.display = True
            log.write(text)
        if self._on_global_log:
            self._on_global_log(f"[scan] {text}", "cyan")

    def run_scan(self) -> None:
        if self._busy:
            return
        self._busy = True
        self._stop_spinner()
        self._start_spinner(tr(self._lang, "scan_scanning"))
        self._log_line(tr(self._lang, "scan_scanning"), show_log_box=False)

        t_apps = list(self._tuishi_apps)
        o_apps = list(self._os_apps)
        app = self.app

        def _worker() -> None:
            results = scan_all_apps(t_apps, o_apps, allow_network=True, max_workers=3)
            if self.is_mounted:
                try:
                    app.call_from_thread(self._on_scan_finished, results)
                except RuntimeError:
                    pass

        def _launch() -> None:
            if self.is_mounted:
                threading.Thread(target=_worker, daemon=True, name="tuishi-scan").start()

        self.set_timer(0.25, _launch)

    def _on_scan_finished(self, results: list[AppScanResult]) -> None:
        self._stop_spinner()
        self._results = results
        self._busy = False
        self._render_results()

    def _render_results(self) -> None:
        if not self.is_mounted:
            return
        lang = self._lang
        ready = [r.app.name for r in self._results if r.requirements and r.all_installed]
        missing = [
            f"{r.app.name} ({', '.join(req.name for req in r.missing_requirements)})"
            for r in self._results
            if r.missing_requirements
        ]
        not_found_count = sum(1 for r in self._results if not r.found_any_info)
        total_missing_bytes = sum(r.missing_size_bytes for r in self._results)
        none_label = tr(lang, "scan_none_label")
        header_line = tr(
            lang,
            "scan_summary_hdr",
            total=len(self._results),
            ready=len(ready),
            missing=len(missing),
            not_found=not_found_count,
        )
        if total_missing_bytes > 0:
            header_line += f"  |  {tr(lang, 'scan_est_missing', size=format_bytes(total_missing_bytes, approx=True))}"
        summary_lines = [
            header_line,
            f"{tr(lang, 'scan_ready_apps')}: {', '.join(ready) if ready else none_label}",
            f"{tr(lang, 'scan_missing_apps')}: {', '.join(missing) if missing else none_label}",
        ]
        self.query_one("#scan-summary-box", Static).update("\n".join(summary_lines))

        scroll = self.query_one("#scan-results-scroll", VerticalScroll)
        scroll.remove_children()
        for res in self._results:
            src_label = "tuishi-apps" if res.app.source == "tuishi" else f"apps/{res.app.os_name}"
            meta_parts: list[str] = []
            if not res.found_any_info:
                meta_parts.append(tr(lang, "scan_not_found"))
            else:
                url = res.repo_url or res.official_url
                head_bits = [b for b in (url, res.summary) if b]
                if head_bits:
                    meta_parts.append(" — ".join(head_bits))
                if not res.requirements:
                    meta_parts.append(tr(lang, "scan_no_reqs"))
            if res.missing_size_bytes > 0:
                meta_parts.append(tr(lang, "scan_est_missing", size=format_bytes(res.missing_size_bytes, approx=True)))

            req_lines = [_format_req_line(req, lang) for req in res.requirements]

            card = ScanCard(classes="scan-card")
            scroll.mount(card)
            hdr = Horizontal(classes="scan-card-hdr")
            card.mount(hdr)
            hdr.mount(Static(f"{res.app.name} ({res.app.folder_name} · {src_label})", classes="scan-card-title", markup=False))
            if res.missing_requirements:
                hdr.mount(
                    InstallAppReqButton(
                        tr(lang, "scan_btn_download"),
                        res,
                        compact=True,
                        classes="scan-dl-btn",
                    )
                )
            elif res.requirements and res.all_installed:
                hdr.mount(Static(tr(lang, "scan_all_installed")))
            if meta_parts:
                card.mount(Static("\n".join(meta_parts), classes="scan-card-meta", markup=False))
            if req_lines:
                card.mount(Static("\n".join(req_lines), classes="scan-card-reqs"))

    def _download_for_targets(self, targets: list[AppScanResult]) -> None:
        if self._busy or not targets:
            return
        self._busy = True
        self._has_install_logs = True
        if not self._fullscreen and self.is_mounted:
            self.query_one("#scan-log", RichLog).display = True
        if self.is_mounted:
            self._start_spinner(tr(self._lang, "scan_installing"))
        app = self.app

        def _worker() -> None:
            def log_cb(msg: str) -> None:
                if self.is_mounted:
                    try:
                        app.call_from_thread(self._log_line, msg, show_log_box=True)
                    except RuntimeError:
                        pass

            for res in targets:
                log_cb(f"[{res.app.name}] -> installing {len(res.missing_requirements)} item(s)...")
                ok, fail = install_requirements_for_app(res, log_cb)
                log_cb(f"[{res.app.name}] done: {ok} installed, {fail} failed/manual")

            def _done() -> None:
                self._stop_spinner()
                self._busy = False
                self._render_results()
                self.post_message(self.RequirementsInstalled())

            if self.is_mounted:
                try:
                    app.call_from_thread(_done)
                except RuntimeError:
                    pass

        threading.Thread(target=_worker, daemon=True, name="tuishi-scan-dl").start()

    @on(Button.Pressed)
    def _on_scan_btn(self, event: Button.Pressed) -> None:
        btn = event.button
        if isinstance(btn, InstallAppReqButton):
            self._download_for_targets([btn.scan_result])
            return
        bid = btn.id or ""
        if bid == "btn-scan-rescan":
            self.run_scan()
        elif bid == "btn-scan-bulk":
            targets = [r for r in self._results if r.missing_requirements]
            self._download_for_targets(targets)
        elif bid == "btn-scan-fullscreen":
            self.post_message(self.ToggleFullscreenRequested())


class ConfirmScanModal(ModalScreen[bool]):
    """Prompt shown after installing an app asking whether to run Scan."""

    DEFAULT_CSS = """
    ConfirmScanModal {
        align: center middle;
        background: rgba(0, 0, 0, 0.72);
    }
    #scan-modal-box {
        width: 62;
        height: auto;
        padding: 2 3;
        background: $surface;
        border: solid $primary 70%;
    }
    #scan-modal-title {
        color: #ffffff;
        text-style: bold;
        margin-bottom: 1;
    }
    #scan-modal-body {
        color: $foreground 85%;
        margin-bottom: 2;
    }
    #scan-modal-actions {
        height: auto;
        align: right middle;
    }
    #scan-modal-actions > Button {
        height: 1;
        min-width: 12;
        margin-left: 1;
        border: none !important;
        padding: 0 2;
        background: $foreground 14%;
        color: #ffffff;
    }
    #btn-scan-yes {
        background: $primary 55%;
    }
    #btn-scan-yes:hover, #btn-scan-yes:focus {
        background: $primary 80%;
    }
    """

    def __init__(self, app_name: str, lang: str = "tr") -> None:
        super().__init__()
        self._app_name = app_name
        self._lang = lang

    def compose(self) -> ComposeResult:
        with Vertical(id="scan-modal-box"):
            yield Static(tr(self._lang, "modal_scan_title"), id="scan-modal-title")
            yield Static(tr(self._lang, "modal_scan_body", name=self._app_name), id="scan-modal-body")
            with Horizontal(id="scan-modal-actions"):
                yield Button(tr(self._lang, "modal_scan_no"), id="btn-scan-no", compact=True)
                yield Button(tr(self._lang, "modal_scan_yes"), id="btn-scan-yes", compact=True)

    def on_mount(self) -> None:
        self.query_one("#btn-scan-yes", Button).focus()

    def on_key(self, event: events.Key) -> None:
        _handle_modal_arrow_keys(self, event, cancel_value=False)

    @on(Button.Pressed, "#btn-scan-no")
    def _no(self) -> None:
        self.dismiss(False)

    @on(Button.Pressed, "#btn-scan-yes")
    def _yes(self) -> None:
        self.dismiss(True)


class ConfirmRemoveModal(ModalScreen[bool]):
    """Confirmation dialog before permanently deleting an installed application folder."""

    DEFAULT_CSS = """
    ConfirmRemoveModal {
        align: center middle;
        background: rgba(0, 0, 0, 0.72);
    }
    #rem-modal-box {
        width: 60;
        height: auto;
        padding: 2 3;
        background: $surface;
        border: solid $error 65%;
    }
    #rem-modal-title {
        color: #ffffff;
        text-style: bold;
        margin-bottom: 1;
    }
    #rem-modal-body {
        color: $foreground 85%;
        margin-bottom: 2;
    }
    #rem-modal-actions {
        height: auto;
        align: right middle;
    }
    #rem-modal-actions > Button {
        height: 1;
        min-width: 10;
        margin-left: 1;
        border: none !important;
        padding: 0 2;
        background: $foreground 14%;
        color: #ffffff;
    }
    #btn-rem-yes {
        background: $error 55%;
    }
    #btn-rem-yes:hover, #btn-rem-yes:focus {
        background: $error 80%;
    }
    """

    def __init__(self, app_entry: AppEntry, lang: str = "tr") -> None:
        super().__init__()
        self._entry = app_entry
        self._lang = lang

    def compose(self) -> ComposeResult:
        with Vertical(id="rem-modal-box"):
            yield Static(tr(self._lang, "modal_rem_title"), id="rem-modal-title")
            yield Static(
                tr(self._lang, "modal_rem_body", name=self._entry.name, path=str(self._entry.directory)),
                id="rem-modal-body",
            )
            with Horizontal(id="rem-modal-actions"):
                yield Button(tr(self._lang, "modal_cancel"), id="btn-rem-no", compact=True)
                yield Button(tr(self._lang, "modal_rem_yes"), id="btn-rem-yes", compact=True)

    def on_mount(self) -> None:
        self.query_one("#btn-rem-no", Button).focus()

    def on_key(self, event: events.Key) -> None:
        _handle_modal_arrow_keys(self, event, cancel_value=False)

    @on(Button.Pressed, "#btn-rem-no")
    def _no(self) -> None:
        self.dismiss(False)

    @on(Button.Pressed, "#btn-rem-yes")
    def _yes(self) -> None:
        self.dismiss(True)


class RemoveAppButton(Button):
    """Per-app delete button holding its AppEntry."""

    def __init__(self, label: str, app_entry: AppEntry, *, compact: bool = True, classes: str = "") -> None:
        super().__init__(label, compact=compact, classes=classes)
        self.app_entry = app_entry


class AppManagerView(VerticalScroll):
    """Install apps (folder, .zip, .rar, .tar.gz, binary) into tuishi-apps or apps/<os> and remove existing apps."""

    class AppsChanged(Message):
        def __init__(self, open_scan: bool = False, removed_app_id: str = "") -> None:
            self.open_scan = open_scan
            self.removed_app_id = removed_app_id
            super().__init__()

    DEFAULT_CSS = """
    AppManagerView {
        height: 1fr;
        padding: 1 3;
        background: transparent;
        scrollbar-size-vertical: 1;
    }
    .mgr-title {
        color: #ffffff;
        text-style: bold;
        margin-bottom: 1;
    }
    .mgr-section {
        color: $primary;
        text-style: bold;
        margin-top: 1;
    }
    .mgr-label {
        color: $foreground 80%;
        margin-top: 1;
    }
    .mgr-opt {
        width: 100%;
        height: 1;
        border: none !important;
        padding: 0 2;
        background: transparent;
        color: $foreground 75%;
        text-align: left;
        content-align: left middle;
        text-style: none;
    }
    .mgr-opt:hover, .mgr-opt:focus {
        background: $foreground 14%;
        color: #ffffff;
    }
    .mgr-opt.opt-active {
        color: #ffffff;
        text-style: bold;
        background: $foreground 8%;
    }
    .mgr-input {
        height: 1;
        width: 100%;
        border: none !important;
        padding: 0 1;
        margin: 0 0 1 0;
        background: $foreground 8%;
        color: #ffffff;
    }
    .mgr-input:focus {
        background: $foreground 14%;
    }
    #btn-mgr-install {
        height: 1;
        min-width: 20;
        padding: 0 2;
        margin-top: 1;
        border: none !important;
        background: $primary 55%;
        color: #ffffff;
    }
    #btn-mgr-install:hover, #btn-mgr-install:focus {
        background: $primary 80%;
    }
    #mgr-status {
        margin-top: 1;
        height: auto;
        color: $foreground 90%;
    }
    #mgr-os-group {
        height: auto;
        width: 100%;
    }
    #mgr-installed-list {
        height: auto;
        width: 100%;
    }
    .mgr-app-row {
        height: 1;
        width: 100%;
        margin-top: 0;
        padding: 0 1;
    }
    .mgr-app-row:hover {
        background: $foreground 6%;
    }
    .mgr-app-name {
        width: 1fr;
        color: #e8eaed;
    }
    .mgr-del-btn {
        height: 1;
        min-width: 8;
        border: none !important;
        padding: 0 2;
        background: $error 45%;
        color: #ffffff;
    }
    .mgr-del-btn:hover, .mgr-del-btn:focus {
        background: $error 80%;
    }
    .mgr-rule {
        color: $foreground 18%;
        margin: 1 0;
    }
    """

    def __init__(self, tuishi_apps: list[AppEntry], os_apps: list[AppEntry], lang: str = "tr") -> None:
        super().__init__()
        self._tuishi_apps = list(tuishi_apps)
        self._os_apps = list(os_apps)
        self._lang = lang
        self._category: str = "external"
        self._target_os: str = detect_os()
        self._os_targets: list[str] = list_os_targets()
        self._busy = False

    def _opt_text(self, selected: bool, text: str) -> str:
        return f"{'●' if selected else '○'} {text}"

    def compose(self) -> ComposeResult:
        yield Static(tr(self._lang, "mgr_title"), id="mgr-title", classes="mgr-title")
        yield Rule(classes="mgr-rule")

        yield Static(tr(self._lang, "mgr_sec_install"), id="mgr-sec-install", classes="mgr-section")
        yield Label(tr(self._lang, "mgr_lbl_cat"), id="mgr-lbl-cat", classes="mgr-label")
        yield Button(
            self._opt_text(self._category == "tuishi", tr(self._lang, "mgr_cat_tuishi")),
            id="mgr-cat-tuishi",
            compact=True,
            classes="mgr-opt" + (" opt-active" if self._category == "tuishi" else ""),
        )
        yield Button(
            self._opt_text(self._category == "external", tr(self._lang, "mgr_cat_external")),
            id="mgr-cat-external",
            compact=True,
            classes="mgr-opt" + (" opt-active" if self._category == "external" else ""),
        )

        with Vertical(id="mgr-os-group"):
            yield Label(tr(self._lang, "mgr_lbl_os"), id="mgr-lbl-os", classes="mgr-label")
            for os_name in self._os_targets:
                active = os_name == self._target_os
                yield Button(
                    self._opt_text(active, os_name),
                    id=f"mgr-os-{os_name}",
                    compact=True,
                    classes="mgr-opt" + (" opt-active" if active else ""),
                )

        yield Label(tr(self._lang, "mgr_lbl_path"), id="mgr-lbl-path", classes="mgr-label")
        yield Input(placeholder=tr(self._lang, "mgr_path_ph"), id="mgr-path-input", classes="mgr-input")
        yield Label(tr(self._lang, "mgr_lbl_name"), id="mgr-lbl-name", classes="mgr-label")
        yield Input(placeholder=tr(self._lang, "mgr_name_ph"), id="mgr-name-input", classes="mgr-input")
        yield Button(tr(self._lang, "mgr_btn_install"), id="btn-mgr-install", compact=True)
        yield Static("", id="mgr-status")

        yield Rule(classes="mgr-rule")
        yield Static(tr(self._lang, "mgr_sec_remove"), id="mgr-sec-remove", classes="mgr-section")
        yield Vertical(id="mgr-installed-list")

    def on_mount(self) -> None:
        self._sync_category_ui()
        self._populate_installed_list()
        self.call_after_refresh(self.focus_default)

    def focus_default(self) -> None:
        try:
            self.query_one("#mgr-cat-tuishi", Button).focus()
        except Exception:
            pass

    def set_apps(self, tuishi_apps: list[AppEntry], os_apps: list[AppEntry]) -> None:
        self._tuishi_apps = list(tuishi_apps)
        self._os_apps = list(os_apps)
        if self.is_mounted:
            self._populate_installed_list()

    def set_language(self, lang: str) -> None:
        self._lang = lang
        if not self.is_mounted:
            return
        self.query_one("#mgr-title", Static).update(tr(lang, "mgr_title"))
        self.query_one("#mgr-sec-install", Static).update(tr(lang, "mgr_sec_install"))
        self.query_one("#mgr-lbl-cat", Label).update(tr(lang, "mgr_lbl_cat"))
        self.query_one("#mgr-lbl-os", Label).update(tr(lang, "mgr_lbl_os"))
        self.query_one("#mgr-lbl-path", Label).update(tr(lang, "mgr_lbl_path"))
        self.query_one("#mgr-path-input", Input).placeholder = tr(lang, "mgr_path_ph")
        self.query_one("#mgr-lbl-name", Label).update(tr(lang, "mgr_lbl_name"))
        self.query_one("#mgr-name-input", Input).placeholder = tr(lang, "mgr_name_ph")
        self.query_one("#btn-mgr-install", Button).label = tr(lang, "mgr_btn_install")
        self.query_one("#mgr-sec-remove", Static).update(tr(lang, "mgr_sec_remove"))
        self._sync_category_ui()
        self._populate_installed_list()

    def _sync_category_ui(self) -> None:
        lang = self._lang
        bt = self.query_one("#mgr-cat-tuishi", Button)
        be = self.query_one("#mgr-cat-external", Button)
        bt.label = self._opt_text(self._category == "tuishi", tr(lang, "mgr_cat_tuishi"))
        be.label = self._opt_text(self._category == "external", tr(lang, "mgr_cat_external"))
        bt.set_class(self._category == "tuishi", "opt-active")
        be.set_class(self._category == "external", "opt-active")

        os_group = self.query_one("#mgr-os-group", Vertical)
        os_group.display = self._category == "external"
        for os_name in self._os_targets:
            ob = self.query_one(f"#mgr-os-{os_name}", Button)
            active = os_name == self._target_os
            ob.label = self._opt_text(active, os_name)
            ob.set_class(active, "opt-active")

    def _populate_installed_list(self) -> None:
        host = self.query_one("#mgr-installed-list", Vertical)
        host.remove_children()
        cur_os = detect_os()
        other_os_apps: list[AppEntry] = []
        for os_name in list_os_targets():
            if os_name != cur_os:
                other_os_apps.extend(discover_os_apps(os_name))
        all_apps = [*self._tuishi_apps, *self._os_apps, *other_os_apps]
        for entry in all_apps:
            if not entry.directory.is_dir():
                continue
            src_tag = "tuishi-apps" if entry.source == "tuishi" else f"apps/{entry.os_name}"
            row = Horizontal(classes="mgr-app-row")
            host.mount(row)
            row.mount(Static(f"  {entry.name}  ({src_tag}/{entry.folder_name})", classes="mgr-app-name"))
            row.mount(RemoveAppButton(tr(self._lang, "mgr_btn_remove"), entry, compact=True, classes="mgr-del-btn"))

    def _nav_controls(self) -> list:
        os_visible = self.query_one("#mgr-os-group", Vertical).display
        controls = []
        for w in self.query("Button, Input"):
            if not w.display:
                continue
            wid = w.id or ""
            if wid.startswith("mgr-os-") and not os_visible:
                continue
            controls.append(w)
        return controls

    def on_key(self, event: events.Key) -> None:
        controls = self._nav_controls()
        if not controls:
            return
        focused = self.app.focused
        if focused not in controls:
            if focused is None or focused is self or self in getattr(focused, "ancestors", ()):
                if event.key == "down":
                    event.prevent_default()
                    event.stop()
                    controls[0].focus()
                    self.scroll_to_widget(controls[0], animate=False)
                elif event.key == "up":
                    event.prevent_default()
                    event.stop()
                    self.post_message(FocusTabBarRequested())
            return
        idx = controls.index(focused)
        if event.key == "up":
            event.prevent_default()
            event.stop()
            if idx == 0:
                self.post_message(FocusTabBarRequested())
            else:
                target = controls[idx - 1]
                target.focus()
                self.scroll_to_widget(target, animate=False)
        elif event.key == "down":
            event.prevent_default()
            event.stop()
            if idx + 1 < len(controls):
                target = controls[idx + 1]
                target.focus()
                self.scroll_to_widget(target, animate=False)

    def _do_install(self) -> None:
        if self._busy:
            return
        src = self.query_one("#mgr-path-input", Input).value
        cname = self.query_one("#mgr-name-input", Input).value
        cat = "tuishi" if self._category == "tuishi" else "external"
        os_name = self._target_os if cat == "external" else None
        status = self.query_one("#mgr-status", Static)
        self._busy = True
        app = self.app

        def _worker() -> None:
            ok, dest, info = install_app_from_source(src, cat, target_os=os_name, custom_name=cname)

            def _done() -> None:
                self._busy = False
                if not ok:
                    status.update(tr(self._lang, "mgr_inst_err", err=info))
                    return
                status.update(tr(self._lang, "mgr_inst_ok", name=info, path=str(dest)))
                self.query_one("#mgr-path-input", Input).value = ""
                self.query_one("#mgr-name-input", Input).value = ""
                self.post_message(self.AppsChanged(open_scan=False))

                def _ask_scan(yes: bool | None) -> None:
                    if yes:
                        self.post_message(self.AppsChanged(open_scan=True))

                app.push_screen(ConfirmScanModal(info, self._lang), callback=_ask_scan)

            if self.is_mounted:
                try:
                    app.call_from_thread(_done)
                except RuntimeError:
                    pass

        threading.Thread(target=_worker, daemon=True, name="tuishi-app-install").start()

    @on(Button.Pressed)
    def _on_mgr_btn(self, event: Button.Pressed) -> None:
        btn = event.button
        if isinstance(btn, RemoveAppButton):
            entry = btn.app_entry

            def _confirm_del(confirmed: bool | None) -> None:
                if not confirmed:
                    return
                self.post_message(self.AppsChanged(open_scan=False, removed_app_id=entry.id))
                ok, info = remove_installed_app(entry)
                status = self.query_one("#mgr-status", Static)
                if ok:
                    status.update(tr(self._lang, "mgr_rem_ok", name=entry.name))
                    self.post_message(self.AppsChanged(open_scan=False))
                    rem_btns = list(self.query(RemoveAppButton))
                    if rem_btns:
                        rem_btns[0].focus()
                    else:
                        self.query_one("#btn-mgr-install", Button).focus()
                else:
                    status.update(tr(self._lang, "mgr_rem_err", err=info))

            self.app.push_screen(ConfirmRemoveModal(entry, self._lang), callback=_confirm_del)
            return

        bid = btn.id or ""
        if bid == "mgr-cat-tuishi":
            self._category = "tuishi"
            self._sync_category_ui()
        elif bid == "mgr-cat-external":
            self._category = "external"
            self._sync_category_ui()
        elif bid.startswith("mgr-os-"):
            self._target_os = bid.removeprefix("mgr-os-")
            self._sync_category_ui()
        elif bid == "btn-mgr-install":
            self._do_install()


class ReleaseAssetButton(Button):
    """Asset pick button inside ReleaseAssetsModal holding its ReleaseAsset."""

    def __init__(self, label: str, asset: ReleaseAsset, *, compact: bool = True, classes: str = "") -> None:
        super().__init__(label, compact=compact, classes=classes)
        self.asset = asset


class ReleaseAssetsModal(ModalScreen[ReleaseAsset | None]):
    """Modal displaying OS-matching GitHub Release assets for the user to download."""

    DEFAULT_CSS = """
    ReleaseAssetsModal {
        align: center middle;
        background: rgba(0, 0, 0, 0.75);
    }
    #gh-rel-box {
        width: 78;
        max-height: 28;
        height: auto;
        padding: 1 2;
        background: $surface;
        border: solid $primary 70%;
    }
    #gh-rel-title {
        color: #ffffff;
        text-style: bold;
        margin-bottom: 1;
    }
    #gh-rel-body {
        color: $foreground 80%;
        margin-bottom: 1;
    }
    #gh-rel-scroll {
        max-height: 16;
        height: auto;
        background: transparent;
        scrollbar-size-vertical: 1;
    }
    .gh-asset-row {
        height: 1;
        width: 100%;
        margin-bottom: 0;
    }
    .gh-asset-row:hover {
        background: $foreground 6%;
    }
    .gh-asset-name {
        width: 1fr;
        color: #e8eaed;
    }
    .gh-asset-btn {
        height: 1;
        min-width: 14;
        border: none !important;
        padding: 0 2;
        background: $primary 50%;
        color: #ffffff;
    }
    .gh-asset-btn:hover, .gh-asset-btn:focus {
        background: $primary;
        color: #0b0c0e;
        text-style: bold;
    }
    #gh-rel-actions {
        height: auto;
        align: right middle;
        margin-top: 1;
    }
    #btn-gh-rel-cancel {
        height: 1;
        min-width: 10;
        border: none !important;
        padding: 0 2;
        background: $foreground 14%;
        color: #ffffff;
    }
    #btn-gh-rel-cancel:hover, #btn-gh-rel-cancel:focus {
        background: $foreground 32%;
        color: #ffffff;
        text-style: bold;
    }
    """

    def __init__(self, repo: GitHubTuiRepo, target_os: str, lang: str = "tr") -> None:
        super().__init__()
        self._repo = repo
        self._target_os = target_os
        self._lang = lang
        self._assets = repo.assets_for_os(target_os)

    def compose(self) -> ComposeResult:
        tag = self._repo.release_tag or "latest"
        with Vertical(id="gh-rel-box"):
            yield Static(
                tr(self._lang, "gh_rel_modal_title", name=self._repo.name, tag=tag),
                id="gh-rel-title",
            )
            yield Static(
                tr(self._lang, "gh_rel_modal_body", os=self._target_os),
                id="gh-rel-body",
            )
            with VerticalScroll(id="gh-rel-scroll"):
                for asset in self._assets:
                    sz = f"  ({asset.size_text})" if asset.size_text else ""
                    with Horizontal(classes="gh-asset-row"):
                        yield Static(f"  {asset.name}{sz}", classes="gh-asset-name")
                        yield ReleaseAssetButton(
                            tr(self._lang, "gh_rel_dl_btn"),
                            asset,
                            compact=True,
                            classes="gh-asset-btn",
                        )
            with Horizontal(id="gh-rel-actions"):
                yield Button(tr(self._lang, "modal_cancel"), id="btn-gh-rel-cancel", compact=True)

    def on_mount(self) -> None:
        self.query_one("#gh-rel-scroll", VerticalScroll).can_focus = False
        btns = [b for b in self.query("Button") if b.display and not b.disabled]
        if btns:
            btns[0].focus()

    def on_key(self, event: events.Key) -> None:
        _handle_modal_arrow_keys(
            self, event, cancel_value=None, scroll_id="#gh-rel-scroll"
        )

    @on(Button.Pressed)
    def _on_btn(self, event: Button.Pressed) -> None:
        if isinstance(event.button, ReleaseAssetButton):
            self.dismiss(event.button.asset)
        elif event.button.id == "btn-gh-rel-cancel":
            self.dismiss(None)


class ConfirmReqInstallModal(ModalScreen[bool]):
    """Prompt shown after downloading a GitHub TUI release asset listing its requirements status."""

    DEFAULT_CSS = """
    ConfirmReqInstallModal {
        align: center middle;
        background: rgba(0, 0, 0, 0.75);
    }
    #gh-req-box {
        width: 74;
        max-height: 26;
        height: auto;
        padding: 1 2;
        background: $surface;
        border: solid $primary 70%;
    }
    #gh-req-title {
        color: #ffffff;
        text-style: bold;
        margin-bottom: 1;
    }
    #gh-req-body {
        color: $foreground 85%;
        margin-bottom: 1;
    }
    #gh-req-list {
        max-height: 12;
        height: auto;
        padding: 0 1;
        margin-bottom: 1;
        background: $background 60%;
    }
    #gh-req-totals {
        color: #ff9e44;
        text-style: bold;
        padding: 0 1;
        margin-bottom: 1;
        height: auto;
    }
    #gh-req-actions {
        height: auto;
        align: right middle;
        margin-top: 1;
    }
    #gh-req-actions > Button {
        height: 1;
        min-width: 12;
        margin-left: 1;
        border: none !important;
        padding: 0 2;
        background: $foreground 14%;
        color: #ffffff;
    }
    #btn-gh-req-yes {
        background: $primary 55%;
    }
    #btn-gh-req-yes:hover, #btn-gh-req-yes:focus {
        background: $primary 80%;
    }
    """

    def __init__(self, repo_name: str, scan_result: AppScanResult, lang: str = "tr") -> None:
        super().__init__()
        self._repo_name = repo_name
        self._scan_result = scan_result
        self._lang = lang

    def compose(self) -> ComposeResult:
        lines = [_format_req_line(req, self._lang, include_status=True) for req in self._scan_result.requirements]
        totals: list[str] = []
        if self._scan_result.missing_size_bytes > 0:
            totals.append(
                tr(
                    self._lang,
                    "gh_req_missing_total",
                    size=format_bytes(self._scan_result.missing_size_bytes, approx=True),
                )
            )
        if self._scan_result.installed_size_bytes > 0:
            totals.append(
                tr(
                    self._lang,
                    "gh_req_installed_total",
                    size=format_bytes(self._scan_result.installed_size_bytes, approx=False),
                )
            )

        has_missing = bool(self._scan_result.missing_requirements)
        with Vertical(id="gh-req-box"):
            yield Static(tr(self._lang, "gh_req_modal_title", name=self._repo_name), id="gh-req-title")
            yield Static(tr(self._lang, "gh_req_modal_body", name=self._repo_name), id="gh-req-body")
            with VerticalScroll(id="gh-req-list"):
                yield Static("\n".join(lines), markup=False)
            if totals:
                yield Static("  " + "  ·  ".join(totals), id="gh-req-totals", markup=False)
            with Horizontal(id="gh-req-actions"):
                if has_missing:
                    yield Button(tr(self._lang, "gh_req_btn_skip"), id="btn-gh-req-no", compact=True)
                    yield Button(tr(self._lang, "gh_req_btn_install"), id="btn-gh-req-yes", compact=True)
                else:
                    yield Button(tr(self._lang, "gh_req_btn_done"), id="btn-gh-req-no", compact=True)

    def on_mount(self) -> None:
        self.query_one("#gh-req-list", VerticalScroll).can_focus = False
        btns = [b for b in self.query("Button") if b.display and not b.disabled]
        if btns:
            btns[-1].focus()

    def on_key(self, event: events.Key) -> None:
        _handle_modal_arrow_keys(self, event, cancel_value=False)

    @on(Button.Pressed, "#btn-gh-req-no")
    def _no(self) -> None:
        self.dismiss(False)

    @on(Button.Pressed, "#btn-gh-req-yes")
    def _yes(self) -> None:
        self.dismiss(True)


class DownloadGitHubAppButton(Button):
    """Per-repo Download trigger holding its GitHubTuiRepo."""

    def __init__(self, label: str, repo: GitHubTuiRepo, *, compact: bool = True, classes: str = "") -> None:
        super().__init__(label, compact=compact, classes=classes)
        self.repo = repo


class GitHubAppCard(Vertical):
    """Focusable GitHub TUI repo card for arrow-key browsing."""

    can_focus = True


class RemoveCuratedListButton(Button):
    """Per-repo remove trigger inside CuratedListsModal holding its repo slug."""

    def __init__(self, label: str, slug: str, *, compact: bool = True, classes: str = "") -> None:
        super().__init__(label, compact=compact, classes=classes)
        self.slug = slug


class CuratedListsModal(ModalScreen[list[str] | None]):
    """Modal allowing the user to view, add, or remove curated GitHub TUI list repositories."""

    DEFAULT_CSS = """
    CuratedListsModal {
        align: center middle;
        background: rgba(0, 0, 0, 0.75);
    }
    #gh-lists-box {
        width: 82;
        max-height: 30;
        height: auto;
        padding: 1 2;
        background: $surface;
        border: solid $primary 70%;
    }
    #gh-lists-title {
        color: #ffffff;
        text-style: bold;
        margin-bottom: 1;
    }
    #gh-lists-hint {
        color: $foreground 75%;
        margin-bottom: 1;
    }
    #gh-lists-scroll {
        max-height: 11;
        height: auto;
        background: $background 55%;
        padding: 0 1;
        margin-bottom: 1;
        scrollbar-size-vertical: 1;
    }
    .gh-list-row {
        height: 1;
        width: 100%;
    }
    .gh-list-row:hover {
        background: $foreground 6%;
    }
    .gh-list-slug {
        width: 1fr;
        color: #e8eaed;
    }
    .gh-list-rem-btn {
        height: 1;
        min-width: 8;
        border: none !important;
        padding: 0 2;
        background: $error 50%;
        color: #ffffff;
    }
    .gh-list-rem-btn:hover, .gh-list-rem-btn:focus {
        background: $error 85%;
        text-style: bold;
    }
    #gh-lists-add-row {
        height: 1;
        width: 100%;
        margin-bottom: 1;
    }
    #gh-list-add-input {
        width: 1fr;
        height: 1;
        border: none !important;
        padding: 0 1;
        background: $foreground 10%;
        color: #ffffff;
    }
    #gh-list-add-input:focus {
        background: $foreground 16%;
    }
    #btn-gh-list-add {
        height: 1;
        min-width: 10;
        margin-left: 1;
        border: none !important;
        padding: 0 2;
        background: $primary 55%;
        color: #ffffff;
    }
    #btn-gh-list-add:hover, #btn-gh-list-add:focus {
        background: $primary;
        color: #0b0c0e;
        text-style: bold;
    }
    #gh-lists-err {
        color: $error;
        height: auto;
        margin-bottom: 1;
    }
    #gh-lists-actions {
        height: auto;
        align: right middle;
    }
    #gh-lists-actions > Button {
        height: 1;
        min-width: 12;
        margin-left: 1;
        border: none !important;
        padding: 0 2;
        background: $foreground 14%;
        color: #ffffff;
    }
    #gh-lists-actions > Button:hover, #gh-lists-actions > Button:focus {
        background: $foreground 28%;
    }
    #btn-gh-list-save {
        background: $primary 60%;
    }
    #btn-gh-list-save:hover, #btn-gh-list-save:focus {
        background: $primary;
        color: #0b0c0e;
        text-style: bold;
    }
    """

    def __init__(self, current_lists: list[str], lang: str = "tr") -> None:
        super().__init__()
        self._lists = list(current_lists)
        self._lang = lang

    def compose(self) -> ComposeResult:
        with Vertical(id="gh-lists-box"):
            yield Static(tr(self._lang, "gh_lists_title"), id="gh-lists-title")
            yield Static(tr(self._lang, "gh_lists_hint"), id="gh-lists-hint")
            yield VerticalScroll(id="gh-lists-scroll")
            with Horizontal(id="gh-lists-add-row"):
                yield Input(placeholder=tr(self._lang, "gh_lists_ph"), id="gh-list-add-input")
                yield Button(tr(self._lang, "gh_lists_add"), id="btn-gh-list-add", compact=True)
            err = Static("", id="gh-lists-err")
            err.display = False
            yield err
            with Horizontal(id="gh-lists-actions"):
                yield Button(tr(self._lang, "gh_lists_defaults"), id="btn-gh-list-defaults", compact=True)
                yield Button(tr(self._lang, "modal_cancel"), id="btn-gh-list-cancel", compact=True)
                yield Button(tr(self._lang, "gh_lists_save"), id="btn-gh-list-save", compact=True)

    def _render_rows(self) -> None:
        scroll = self.query_one("#gh-lists-scroll", VerticalScroll)
        scroll.remove_children()
        rows: list[Widget] = []
        for slug in self._lists:
            rows.append(
                Horizontal(
                    Static(f"  {slug}  (https://github.com/{slug})", classes="gh-list-slug", markup=False),
                    RemoveCuratedListButton(
                        tr(self._lang, "gh_lists_remove"), slug, compact=True, classes="gh-list-rem-btn"
                    ),
                    classes="gh-list-row",
                )
            )
        if rows:
            scroll.mount(*rows)

    def _set_error(self, msg: str) -> None:
        err = self.query_one("#gh-lists-err", Static)
        err.update(msg)
        err.display = bool(msg)

    def on_mount(self) -> None:
        self.query_one("#gh-lists-scroll", VerticalScroll).can_focus = False
        self._render_rows()
        self.query_one("#gh-list-add-input", Input).focus()

    def _try_add_repo(self) -> None:
        inp = self.query_one("#gh-list-add-input", Input)
        slug = parse_github_repo_slug(inp.value)
        if not slug:
            self._set_error(tr(self._lang, "gh_lists_invalid"))
            return
        if any(existing.lower() == slug.lower() for existing in self._lists):
            self._set_error(tr(self._lang, "gh_lists_dup"))
            return
        self._lists.append(slug)
        inp.value = ""
        self._set_error("")
        self._render_rows()

    def on_key(self, event: events.Key) -> None:
        if event.key == "escape":
            event.prevent_default()
            event.stop()
            self.dismiss(None)
            return
        focused = self.app.focused
        inp = self.query_one("#gh-list-add-input", Input)
        if focused is inp:
            if event.key in ("left", "right"):
                return
            if event.key == "enter":
                event.prevent_default()
                event.stop()
                self._try_add_repo()
                return
            if event.key == "up":
                rem_btns = list(self.query(RemoveCuratedListButton))
                if rem_btns:
                    rem_btns[-1].focus()
                    event.prevent_default()
                    event.stop()
                return
            if event.key == "down":
                self.query_one("#btn-gh-list-save", Button).focus()
                event.prevent_default()
                event.stop()
                return
        if event.key in ("up", "down", "left", "right"):
            controls = [
                *[b for b in self.query("Button") if b.display and not b.disabled],
            ]
            # Insert input right before #btn-gh-list-add so vertical traversal visits the input naturally
            add_btn = self.query_one("#btn-gh-list-add", Button)
            if add_btn in controls:
                controls.insert(controls.index(add_btn), inp)
            if not controls:
                return
            if focused in controls:
                idx = controls.index(focused)
                step = 1 if event.key in ("down", "right") else -1
                nxt = controls[(idx + step) % len(controls)]
            else:
                nxt = controls[0] if event.key in ("down", "right") else controls[-1]
            nxt.focus()
            scroll = self.query_one("#gh-lists-scroll", VerticalScroll)
            if scroll in nxt.ancestors:
                scroll.scroll_to_widget(nxt, animate=False)
            event.prevent_default()
            event.stop()

    @on(Button.Pressed)
    def _on_btn(self, event: Button.Pressed) -> None:
        btn = event.button
        if isinstance(btn, RemoveCuratedListButton):
            self._lists = [s for s in self._lists if s != btn.slug]
            self._set_error("")
            self._render_rows()
            self.query_one("#gh-list-add-input", Input).focus()
            return
        bid = btn.id or ""
        if bid == "btn-gh-list-add":
            self._try_add_repo()
        elif bid == "btn-gh-list-defaults":
            self._lists = list(DEFAULT_GITHUB_CURATED_LISTS)
            self._set_error("")
            self._render_rows()
        elif bid == "btn-gh-list-cancel":
            self.dismiss(None)
        elif bid == "btn-gh-list-save":
            if not self._lists:
                self._set_error(tr(self._lang, "gh_lists_empty"))
                return
            self.dismiss(list(self._lists))


class GitHubTuisView(Vertical):
    """Curated GitHub Awesome-TUI store with OS release-asset filtering and dependency prompts."""

    class ToggleFullscreenRequested(Message):
        pass

    class AppsInstalled(Message):
        pass

    class CuratedListsUpdated(Message):
        def __init__(self, lists: list[str]) -> None:
            self.lists = lists
            super().__init__()

    DEFAULT_CSS = """
    GitHubTuisView {
        height: 1fr;
        padding: 1 2 0 2;
        background: transparent;
    }
    GitHubTuisView.gh-fullscreen {
        padding: 0 1;
    }
    #gh-header-row {
        height: 1;
        width: 100%;
        margin-bottom: 1;
    }
    #gh-title {
        width: 1fr;
        color: #ffffff;
        text-style: bold;
    }
    #gh-header-row > Button {
        height: 1;
        min-width: 10;
        border: none !important;
        padding: 0 2;
        margin-left: 1;
        background: $foreground 14%;
        color: #ffffff;
    }
    #gh-header-row > Button:hover, #gh-header-row > Button:focus {
        background: $primary 55%;
        color: #ffffff;
        text-style: bold;
    }
    #gh-filter-row {
        height: 1;
        width: 100%;
        margin-bottom: 1;
    }
    .gh-os-btn {
        height: 1;
        min-width: 6;
        width: auto;
        border: none !important;
        padding: 0 1;
        margin-right: 1;
        background: $foreground 8%;
        color: $foreground 75%;
        text-style: none;
    }
    .gh-os-btn:hover, .gh-os-btn:focus {
        background: $foreground 18%;
        color: #ffffff;
    }
    .gh-os-btn.opt-active {
        background: $primary 50%;
        color: #ffffff;
        text-style: bold;
    }
    #gh-search {
        width: 1fr;
        height: 1;
        border: none !important;
        padding: 0 1;
        background: $foreground 8%;
        color: #ffffff;
    }
    #gh-search:focus {
        background: $foreground 14%;
    }
    #gh-status-box {
        height: auto;
        padding: 0 1;
        margin-bottom: 1;
        background: $surface;
        border: none;
        border-left: solid $primary 55%;
        color: #e8eaed;
    }
    #gh-results-scroll {
        height: 1fr;
        background: transparent;
        scrollbar-size-vertical: 1;
    }
    .gh-card {
        height: auto;
        padding: 0 1;
        margin-bottom: 1;
        background: $surface;
        border: none;
        border-left: solid $foreground 24%;
    }
    .gh-card:focus {
        background: $foreground 12%;
        border-left: outer #ffffff;
    }
    .gh-card-hdr {
        height: 1;
        width: 100%;
    }
    .gh-card-title {
        width: 1fr;
        color: #ffffff;
        text-style: bold;
    }
    .gh-dl-btn {
        height: 1;
        min-width: 12;
        border: none !important;
        padding: 0 2;
        background: $primary 45%;
        color: #ffffff;
    }
    .gh-dl-btn:hover, .gh-dl-btn:focus {
        background: $primary 80%;
    }
    .gh-card-meta {
        color: $foreground 75%;
        height: auto;
    }
    .gh-more-btn {
        height: 1;
        width: 100%;
        border: none !important;
        background: $foreground 12%;
        color: #ffffff;
        margin-bottom: 1;
    }
    .gh-more-btn:hover, .gh-more-btn:focus {
        background: $primary 45%;
    }
    #gh-log {
        height: 5;
        margin-top: 1;
        background: #0d0e11;
        border: solid $foreground 20%;
        padding: 0 1;
    }
    """

    def __init__(
        self,
        lang: str = "tr",
        on_global_log: Callable[[str, str], None] | None = None,
        keybindings: dict[str, str] | None = None,
        curated_lists: list[str] | None = None,
    ) -> None:
        super().__init__()
        self._lang = lang
        self._on_global_log = on_global_log
        self._keybindings: dict[str, str] = dict(DEFAULT_KEYBINDINGS)
        if keybindings:
            self._keybindings.update(keybindings)
        self._curated_lists: list[str] = (
            list(curated_lists) if curated_lists is not None else list(DEFAULT_GITHUB_CURATED_LISTS)
        )
        self._os_targets = list_os_targets()
        self._target_os = detect_os()
        self._repos: list[GitHubTuiRepo] = []
        self._busy = False
        self._fullscreen = False
        self._has_dl_logs = False
        self._display_limit = 60
        self._spinner_timer = None
        self._spinner_idx = 0
        self._spinner_msg = ""
        self._spin_started_at = 0.0
        self._scan_done = 0
        self._scan_total = 0
        self._scan_phase = "idle"
        self._cards_dirty = False
        self._last_cards_render = 0.0
        self._scan_stop_event: threading.Event | None = None
        self._meta_stop_event: threading.Event | None = None
        self._meta_busy = False
        self._loaded_from_cache_ts: float = 0.0

    def _fs_btn_label(self, enabled: bool | None = None) -> Text:
        is_fs = self._fullscreen if enabled is None else enabled
        txt = tr(self._lang, "scan_btn_fs_exit" if is_fs else "scan_btn_fs")
        k = self._keybindings.get("fullscreen", DEFAULT_KEYBINDINGS["fullscreen"])
        if not k:
            return Text(txt, style="#e8eaed")
        return Text.assemble((k, "bold #ff9e44"), (" ", ""), (txt, "#e8eaed"))

    def compose(self) -> ComposeResult:
        with Horizontal(id="gh-header-row"):
            yield Static(tr(self._lang, "gh_title"), id="gh-title")
            yield Button(tr(self._lang, "gh_btn_refresh"), id="btn-gh-refresh", compact=True)
            yield Button(tr(self._lang, "gh_btn_lists"), id="btn-gh-lists", compact=True)
            yield Button(self._fs_btn_label(False), id="btn-gh-fullscreen", compact=True)
        with Horizontal(id="gh-filter-row"):
            for os_name in self._os_targets:
                active = os_name == self._target_os
                yield Button(
                    os_name,
                    id=f"gh-os-{os_name}",
                    compact=True,
                    classes="gh-os-btn" + (" opt-active" if active else ""),
                )
            yield Input(placeholder=tr(self._lang, "gh_search_ph"), id="gh-search")
        yield Static(f"{_SCAN_SPINNER_FRAMES[0]} {tr(self._lang, 'gh_loading_index')}", id="gh-status-box")
        yield VerticalScroll(id="gh-results-scroll")
        log = RichLog(id="gh-log", highlight=True, markup=False, wrap=True, max_lines=300)
        log.display = False
        yield log

    def on_mount(self) -> None:
        self.call_after_refresh(self.run_catalog_scan, False)

    def on_unmount(self) -> None:
        if self._scan_stop_event is not None:
            self._scan_stop_event.set()
        if self._meta_stop_event is not None:
            self._meta_stop_event.set()
        self._stop_spinner()

    def focus_default(self) -> None:
        if self.is_mounted:
            self.query_one("#btn-gh-refresh", Button).focus()

    def set_fullscreen_chrome(self, enabled: bool) -> None:
        self._fullscreen = enabled
        self.set_class(enabled, "gh-fullscreen")
        if not self.is_mounted:
            return
        self.query_one("#gh-filter-row", Horizontal).display = not enabled
        self.query_one("#gh-status-box", Static).display = not enabled
        self.query_one("#gh-log", RichLog).display = (not enabled) and self._has_dl_logs
        self.query_one("#btn-gh-fullscreen", Button).label = self._fs_btn_label(enabled)

    def update_keybindings(self, keybindings: dict[str, str]) -> None:
        self._keybindings.update(keybindings)
        if self.is_mounted:
            self.query_one("#btn-gh-fullscreen", Button).label = self._fs_btn_label()

    def set_language(self, lang: str) -> None:
        self._lang = lang
        if not self.is_mounted:
            return
        self.query_one("#gh-title", Static).update(tr(lang, "gh_title"))
        self.query_one("#btn-gh-refresh", Button).label = tr(lang, "gh_btn_refresh")
        self.query_one("#btn-gh-lists", Button).label = tr(lang, "gh_btn_lists")
        self.query_one("#btn-gh-fullscreen", Button).label = self._fs_btn_label()
        self.query_one("#gh-search", Input).placeholder = tr(lang, "gh_search_ph")
        if not self._busy:
            self._render_cards()

    def _start_spinner(self, msg: str) -> None:
        import time as _time
        self._spinner_msg = msg
        self._spinner_idx = 0
        self._spin_started_at = _time.monotonic()
        self._tick_spinner()
        if self._spinner_timer is None:
            self._spinner_timer = self.set_interval(0.1, self._tick_spinner)

    def _stop_spinner(self) -> None:
        if self._spinner_timer is not None:
            self._spinner_timer.stop()
            self._spinner_timer = None

    def _tick_spinner(self) -> None:
        import time as _time
        if not self._busy:
            return
        frame = _SCAN_SPINNER_FRAMES[self._spinner_idx % len(_SCAN_SPINNER_FRAMES)]
        self._spinner_idx += 1
        now = _time.monotonic()
        elapsed = max(0.0, now - self._spin_started_at)
        if self._scan_phase == "releases" and self._scan_total > 0:
            msg = tr(
                self._lang,
                "gh_loading_rel",
                os=self._target_os,
                done=self._scan_done,
                total=self._scan_total,
                matched=self._count_matching_os(),
            )
            if self._cards_dirty and (now - self._last_cards_render) >= 1.8:
                self._cards_dirty = False
                self._last_cards_render = now
                self._render_cards(update_status=False)
        else:
            msg = self._spinner_msg
        try:
            self.query_one("#gh-status-box", Static).update(f"{frame} {msg}  ({elapsed:.1f}s)")
        except Exception:
            pass

    def _log_line(self, text: str, *, show_log_box: bool = True) -> None:
        if self.is_mounted:
            log = self.query_one("#gh-log", RichLog)
            if show_log_box:
                self._has_dl_logs = True
                if not self._fullscreen:
                    log.display = True
            log.write(text)
        if self._on_global_log:
            self._on_global_log(f"[github-tuis] {text}", "cyan")

    def set_target_os(self, os_name: str) -> None:
        if os_name in self._os_targets and os_name != self._target_os:
            self._target_os = os_name
            self._display_limit = 60
            if self.is_mounted:
                for o in self._os_targets:
                    self.query_one(f"#gh-os-{o}", Button).set_class(o == os_name, "opt-active")
                self._render_cards(update_status=True)
                self._start_meta_enrichment()

    def run_catalog_scan(self, force_refresh: bool = False) -> None:
        if self._busy:
            return
        if not force_refresh:
            has_cache, cache_ts = has_saved_github_cache(curated_lists=self._curated_lists)
            if has_cache:
                self._repos = fetch_curated_catalog(
                    allow_network=False,
                    force_refresh=False,
                    curated_lists=self._curated_lists,
                )
                self._loaded_from_cache_ts = cache_ts
                self._scan_phase = "idle"
                self._busy = False
                self._render_cards(update_status=True)
                self._start_meta_enrichment()
                return

        import time as _time
        self._loaded_from_cache_ts = 0.0
        self._busy = True
        self._scan_phase = "index"
        self._scan_done = 0
        self._scan_total = 0
        self._cards_dirty = False
        self._last_cards_render = _time.monotonic()
        stop_ev = threading.Event()
        self._scan_stop_event = stop_ev
        self._stop_spinner()
        self._start_spinner(tr(self._lang, "gh_loading_index"))
        app = self.app
        active_lists = list(self._curated_lists)

        def _worker() -> None:
            repos = fetch_curated_catalog(
                allow_network=True,
                force_refresh=force_refresh,
                curated_lists=active_lists,
            )
            if stop_ev.is_set():
                return

            self._repos = repos
            self._scan_total = len(repos)
            self._scan_done = 0
            self._scan_phase = "releases"
            self._cards_dirty = True

            def _on_progress(done_cnt: int, total_cnt: int) -> None:
                # Non-blocking counter update; UI timer renders smoothly without blocking worker threads!
                self._scan_done = done_cnt
                self._scan_total = total_cnt
                self._cards_dirty = True

            resolve_releases_streaming(
                repos,
                on_batch=_on_progress,
                force_refresh=force_refresh,
                max_workers=6,
                stop_event=stop_ev,
            )

            def _done() -> None:
                self._scan_phase = "idle"
                self._stop_spinner()
                self._busy = False
                self._render_cards(update_status=True)
                self._start_meta_enrichment()

            if self.is_mounted and not stop_ev.is_set():
                try:
                    app.call_from_thread(_done)
                except RuntimeError:
                    pass

        def _launch() -> None:
            if self.is_mounted and not stop_ev.is_set():
                threading.Thread(target=_worker, daemon=True, name="tuishi-gh-scan").start()

        self.set_timer(0.15, _launch)

    def _start_meta_enrichment(self) -> None:
        """Backfill stars, watching, forks, language, and updated dates smoothly into cache."""
        if self._meta_busy or not self.is_mounted:
            return
        target_os = self._target_os
        pending = [r for r in self._repos if r.assets_for_os(target_os) and not r.meta_checked]
        if not pending:
            return
        self._meta_busy = True
        stop_ev = threading.Event()
        self._meta_stop_event = stop_ev
        app = self.app
        repos_ref = list(self._repos)
        last_ui = [0.0]

        def _worker() -> None:
            import time as _t

            def _on_batch(_d: int, _tot: int) -> None:
                now = _t.monotonic()
                if now - last_ui[0] >= 2.0 and self.is_mounted and not stop_ev.is_set():
                    last_ui[0] = now
                    try:
                        app.call_from_thread(self._render_cards, update_status=False)
                    except RuntimeError:
                        pass

            try:
                enrich_repo_metadata_streaming(
                    repos_ref,
                    on_batch=_on_batch,
                    target_os=target_os,
                    max_workers=6,
                    stop_event=stop_ev,
                )
            finally:
                def _finish() -> None:
                    self._meta_busy = False
                    if self.is_mounted and not self._busy:
                        self._render_cards(update_status=False)

                if self.is_mounted and not stop_ev.is_set():
                    try:
                        app.call_from_thread(_finish)
                    except RuntimeError:
                        pass

        threading.Thread(target=_worker, daemon=True, name="tuishi-gh-meta").start()

    @staticmethod
    def _format_compact_count(num: int | None) -> str:
        if num is None:
            return "—"
        if num >= 1000:
            val = num / 1000.0
            return f"{val:.1f}k" if val < 100 else f"{int(round(val))}k"
        return str(num)

    @staticmethod
    def _format_updated(iso_ts: str, lang: str) -> str:
        if not iso_ts:
            return ""
        try:
            dt = datetime.fromisoformat(iso_ts.replace("Z", "+00:00"))
            now = datetime.now(dt.tzinfo)
            delta_s = max(0, int((now - dt).total_seconds()))
            if delta_s < 120:
                when = tr(lang, "gh_stat_just_now")
            elif delta_s < 3600:
                when = tr(lang, "gh_stat_mins_ago", n=delta_s // 60)
            elif delta_s < 86400:
                when = tr(lang, "gh_stat_hours_ago", n=delta_s // 3600)
            elif delta_s < 30 * 86400:
                when = tr(lang, "gh_stat_days_ago", n=delta_s // 86400)
            else:
                when = dt.strftime("%d.%m.%Y") if lang == "tr" else dt.strftime("%b %d, %Y").replace(" 0", " ")
            return tr(lang, "gh_stat_updated", when=when)
        except Exception:
            return ""

    def _repo_stats_line(self, repo: GitHubTuiRepo, lang: str) -> str:
        bits: list[str] = []
        if repo.stars is not None:
            bits.append(f"★ {self._format_compact_count(repo.stars)}")
        if repo.watchers is not None:
            bits.append(f"👁 {self._format_compact_count(repo.watchers)}")
        if repo.forks is not None:
            bits.append(f"⑂ {self._format_compact_count(repo.forks)}")
        if repo.language:
            bits.append(repo.language)
        upd = self._format_updated(repo.updated_at, lang)
        if upd:
            bits.append(upd)
        return "  ·  ".join(bits)

    def _count_matching_os(self) -> int:
        return sum(1 for r in self._repos if r.assets_for_os(self._target_os))

    def _filtered_repos(self) -> list[GitHubTuiRepo]:
        q = self.query_one("#gh-search", Input).value.strip().lower() if self.is_mounted else ""
        out: list[GitHubTuiRepo] = []
        for r in self._repos:
            if not r.assets_for_os(self._target_os):
                continue
            if q:
                hay = f"{r.name} {r.slug} {r.summary} {r.category}".lower()
                if q not in hay:
                    continue
            out.append(r)
        return out

    def _render_cards(self, *, update_status: bool = True) -> None:
        if not self.is_mounted:
            return
        lang = self._lang
        filtered = self._filtered_repos()
        if update_status and not self._busy:
            if self._loaded_from_cache_ts > 0:
                ts_str = datetime.fromtimestamp(self._loaded_from_cache_ts).strftime("%d.%m.%Y %H:%M")
                status_text = tr(
                    lang,
                    "gh_summary_cached",
                    os=self._target_os,
                    matched=len(filtered),
                    ts=ts_str,
                )
            else:
                status_text = tr(
                    lang,
                    "gh_summary_done",
                    os=self._target_os,
                    matched=len(filtered),
                    total=len(self._repos),
                )
            self.query_one("#gh-status-box", Static).update(status_text)

        scroll = self.query_one("#gh-results-scroll", VerticalScroll)
        scroll.remove_children()
        if not filtered:
            if not self._busy:
                scroll.mount(Static(f"\n  {tr(lang, 'gh_no_matches')}"))
            return

        shown = filtered[: self._display_limit]
        cards_batch: list[Widget] = []
        for repo in shown:
            os_assets = repo.assets_for_os(self._target_os)
            tag_bit = f" · {repo.release_tag}" if repo.release_tag else ""
            cat_bit = f" · {repo.category}" if repo.category else ""
            dl_btn = DownloadGitHubAppButton(
                tr(lang, "gh_btn_download", count=len(os_assets)),
                repo,
                compact=True,
                classes="gh-dl-btn",
            )
            title_txt: str | Text
            if repo.is_new:
                title_txt = Text.assemble(
                    (tr(lang, "gh_new_badge"), "bold #7ee787"),
                    (f"{repo.name}  ({repo.slug}{tag_bit}{cat_bit})", ""),
                )
            else:
                title_txt = f"{repo.name}  ({repo.slug}{tag_bit}{cat_bit})"
            hdr = Horizontal(
                Static(title_txt, classes="gh-card-title", markup=False),
                dl_btn,
                classes="gh-card-hdr",
            )
            meta_lines = [repo.repo_url]
            stats_line = self._repo_stats_line(repo, lang)
            if stats_line:
                meta_lines.append(stats_line)
            if repo.summary:
                meta_lines.append(repo.summary)
            cards_batch.append(GitHubAppCard(hdr, Static("\n".join(meta_lines), classes="gh-card-meta", markup=False), classes="gh-card"))

        if len(filtered) > len(shown):
            rem = len(filtered) - len(shown)
            cards_batch.append(Button(f"+ {rem} ...", classes="gh-more-btn", compact=True))
        if cards_batch:
            scroll.mount(*cards_batch)

    @on(Input.Changed, "#gh-search")
    def _on_search_changed(self, _event: Input.Changed) -> None:
        self._display_limit = 60
        self._render_cards(update_status=True)

    def _start_asset_download(self, repo: GitHubTuiRepo, asset: ReleaseAsset) -> None:
        if self._busy:
            return
        target_os = self._target_os
        self._busy = True
        self._has_dl_logs = True
        if not self._fullscreen and self.is_mounted:
            self.query_one("#gh-log", RichLog).display = True
        self._start_spinner(tr(self._lang, "gh_dl_start", asset=asset.name, os=target_os))
        self._log_line(tr(self._lang, "gh_dl_start", asset=asset.name, os=target_os))
        app = self.app

        def _worker() -> None:
            def prog(msg: str) -> None:
                if self.is_mounted:
                    try:
                        app.call_from_thread(self._log_line, msg)
                    except RuntimeError:
                        pass

            ok, entry, scan_res, info = download_and_install_release_asset(
                repo, asset, target_os=target_os, progress_cb=prog
            )

            def _done() -> None:
                self._stop_spinner()
                self._busy = False
                if not ok:
                    err_msg = tr(self._lang, "gh_dl_err", err=info)
                    self._log_line(err_msg)
                    self.query_one("#gh-status-box", Static).update(err_msg)
                    return

                done_msg = tr(self._lang, "gh_dl_done", name=repo.name, path=info)
                self._log_line(done_msg)
                self.query_one("#gh-status-box", Static).update(done_msg)
                self.post_message(self.AppsInstalled())

                if scan_res and scan_res.requirements:
                    def _on_req_choice(install_missing: bool | None) -> None:
                        if install_missing and scan_res.missing_requirements:
                            self._install_missing_reqs(repo.name, scan_res)

                    app.push_screen(
                        ConfirmReqInstallModal(repo.name, scan_res, lang=self._lang),
                        callback=_on_req_choice,
                    )

            if self.is_mounted:
                try:
                    app.call_from_thread(_done)
                except RuntimeError:
                    pass

        threading.Thread(target=_worker, daemon=True, name="tuishi-gh-dl").start()

    def _install_missing_reqs(self, repo_name: str, scan_res: AppScanResult) -> None:
        if self._busy:
            return
        self._busy = True
        self._start_spinner(tr(self._lang, "scan_installing"))
        app = self.app

        def _worker() -> None:
            def log_cb(msg: str) -> None:
                if self.is_mounted:
                    try:
                        app.call_from_thread(self._log_line, msg)
                    except RuntimeError:
                        pass

            ok, fail = install_requirements_for_app(scan_res, log_cb)
            log_cb(f"[{repo_name}] deps: {ok} installed, {fail} failed/manual")

            def _done() -> None:
                self._stop_spinner()
                self._busy = False
                self._render_cards(update_status=True)
                self.post_message(self.AppsInstalled())

            if self.is_mounted:
                try:
                    app.call_from_thread(_done)
                except RuntimeError:
                    pass

        threading.Thread(target=_worker, daemon=True, name="tuishi-gh-deps").start()

    def on_key(self, event: events.Key) -> None:
        hdr_btns = [
            self.query_one("#btn-gh-refresh", Button),
            self.query_one("#btn-gh-lists", Button),
            self.query_one("#btn-gh-fullscreen", Button),
        ]
        os_btns = [self.query_one(f"#gh-os-{o}", Button) for o in self._os_targets]
        filter_row = [*os_btns, self.query_one("#gh-search", Input)]
        scroll = self.query_one("#gh-results-scroll", VerticalScroll)
        cards = list(scroll.query(GitHubAppCard))
        more_btns = list(scroll.query(".gh-more-btn"))
        nav_items = [*cards, *more_btns]
        focused = self.app.focused

        if focused in hdr_btns:
            idx = hdr_btns.index(focused)
            if event.key == "up":
                event.prevent_default()
                event.stop()
                self.post_message(FocusTabBarRequested())
            elif event.key == "left":
                hdr_btns[(idx - 1) % len(hdr_btns)].focus()
                event.prevent_default()
                event.stop()
            elif event.key == "right":
                hdr_btns[(idx + 1) % len(hdr_btns)].focus()
                event.prevent_default()
                event.stop()
            elif event.key == "down":
                filter_row[0].focus()
                event.prevent_default()
                event.stop()
            return

        if focused in filter_row:
            idx = filter_row.index(focused)
            if event.key == "up":
                hdr_btns[0].focus()
                event.prevent_default()
                event.stop()
            elif event.key == "down" and nav_items:
                nav_items[0].focus()
                scroll.scroll_to_widget(nav_items[0], animate=False)
                event.prevent_default()
                event.stop()
            elif event.key == "right" and focused is not self.query_one("#gh-search", Input):
                filter_row[(idx + 1) % len(filter_row)].focus()
                event.prevent_default()
                event.stop()
            elif event.key == "left" and focused is not self.query_one("#gh-search", Input):
                filter_row[(idx - 1) % len(filter_row)].focus()
                event.prevent_default()
                event.stop()
            return

        if isinstance(focused, (GitHubAppCard, DownloadGitHubAppButton)) or focused in more_btns:
            cur_item = (
                focused
                if (isinstance(focused, GitHubAppCard) or focused in more_btns)
                else next((a for a in focused.ancestors if isinstance(a, GitHubAppCard)), None)
            )
            if cur_item is None or cur_item not in nav_items:
                return
            cidx = nav_items.index(cur_item)
            if event.key == "up":
                event.prevent_default()
                event.stop()
                if cidx == 0:
                    filter_row[0].focus()
                else:
                    target = nav_items[cidx - 1]
                    target.focus()
                    scroll.scroll_to_widget(target, animate=False)
            elif event.key == "down":
                event.prevent_default()
                event.stop()
                if cidx + 1 < len(nav_items):
                    target = nav_items[cidx + 1]
                    target.focus()
                    scroll.scroll_to_widget(target, animate=False)
            elif event.key == "right" and isinstance(focused, GitHubAppCard):
                btns = list(focused.query(DownloadGitHubAppButton))
                if btns:
                    btns[0].focus()
                    event.prevent_default()
                    event.stop()
            elif event.key == "left" and isinstance(focused, DownloadGitHubAppButton):
                cur_item.focus()
                event.prevent_default()
                event.stop()

    @on(Button.Pressed)
    def _on_gh_btn(self, event: Button.Pressed) -> None:
        btn = event.button
        if isinstance(btn, DownloadGitHubAppButton):
            repo = btn.repo
            if not repo.assets_for_os(self._target_os):
                return

            def _picked(asset: ReleaseAsset | None) -> None:
                if asset is not None:
                    self._start_asset_download(repo, asset)

            self.app.push_screen(ReleaseAssetsModal(repo, self._target_os, lang=self._lang), callback=_picked)
            return

        bid = btn.id or ""
        if bid == "btn-gh-refresh":
            self.run_catalog_scan(force_refresh=True)
        elif bid == "btn-gh-lists":
            if self._busy:
                return

            def _on_lists(updated: list[str] | None) -> None:
                if updated is None:
                    return
                self._curated_lists = list(updated)
                self.post_message(self.CuratedListsUpdated(list(updated)))
                self.run_catalog_scan(force_refresh=True)

            self.app.push_screen(
                CuratedListsModal(self._curated_lists, lang=self._lang),
                callback=_on_lists,
            )
        elif bid == "btn-gh-fullscreen":
            self.post_message(self.ToggleFullscreenRequested())
        elif btn.has_class("gh-more-btn"):
            prev_limit = self._display_limit
            self._display_limit += 60
            self._render_cards(update_status=False)
            def _focus_next() -> None:
                all_cards = list(self.query_one("#gh-results-scroll", VerticalScroll).query(GitHubAppCard))
                if len(all_cards) > prev_limit:
                    all_cards[prev_limit].focus()
                    self.query_one("#gh-results-scroll", VerticalScroll).scroll_to_widget(all_cards[prev_limit], animate=False)
            self.call_after_refresh(_focus_next)
        elif bid.startswith("gh-os-"):
            new_os = bid.removeprefix("gh-os-")
            if new_os != self._target_os:
                self._target_os = new_os
                self._display_limit = 60
                for os_name in self._os_targets:
                    self.query_one(f"#gh-os-{os_name}", Button).set_class(os_name == new_os, "opt-active")
                self._render_cards(update_status=True)
                self._start_meta_enrichment()


class ShellOptionButton(Button):
    """Per-shell button inside TerminalPickerModal holding its ShellOption."""

    def __init__(self, label: str, shell: ShellOption, *, compact: bool = True, classes: str = "") -> None:
        super().__init__(label, compact=compact, classes=classes)
        self.shell = shell


class TerminalPickerModal(ModalScreen[ShellOption | None]):
    """Modal letting the user pick which detected terminal/shell to open in a tuishi tab."""

    DEFAULT_CSS = """
    TerminalPickerModal {
        align: center middle;
        background: rgba(0, 0, 0, 0.75);
    }
    #term-pick-box {
        width: 78;
        max-height: 28;
        height: auto;
        padding: 1 2;
        background: $surface;
        border: solid $primary 70%;
    }
    #term-pick-title {
        color: #ffffff;
        text-style: bold;
        margin-bottom: 1;
    }
    #term-pick-body {
        color: $foreground 80%;
        margin-bottom: 1;
    }
    #term-pick-scroll {
        max-height: 15;
        height: auto;
        background: transparent;
        scrollbar-size-vertical: 1;
    }
    .term-pick-btn {
        width: 100%;
        height: 1;
        border: none !important;
        padding: 0 2;
        margin-bottom: 0;
        content-align: left middle;
        text-align: left;
        background: $foreground 8%;
        color: #e8eaed;
        text-style: none;
    }
    .term-pick-btn:hover, .term-pick-btn:focus {
        background: $primary;
        color: #0b0c0e;
        text-style: bold;
    }
    #term-pick-actions {
        height: auto;
        align: right middle;
        margin-top: 1;
    }
    #btn-term-cancel {
        height: 1;
        min-width: 10;
        border: none !important;
        padding: 0 2;
        background: $foreground 14%;
        color: #ffffff;
    }
    #btn-term-cancel:hover, #btn-term-cancel:focus {
        background: $foreground 32%;
        color: #ffffff;
        text-style: bold;
    }
    """

    def __init__(self, shells: list[ShellOption], lang: str = "tr") -> None:
        super().__init__()
        self._shells = list(shells)
        self._lang = lang

    def compose(self) -> ComposeResult:
        with Vertical(id="term-pick-box"):
            yield Static(tr(self._lang, "term_pick_title"), id="term-pick-title")
            yield Static(tr(self._lang, "term_pick_body", count=len(self._shells)), id="term-pick-body")
            with VerticalScroll(id="term-pick-scroll"):
                for sh in self._shells:
                    yield ShellOptionButton(
                        f"› {sh.name}  ({sh.detail})",
                        sh,
                        compact=True,
                        classes="term-pick-btn",
                    )
            with Horizontal(id="term-pick-actions"):
                yield Button(tr(self._lang, "modal_cancel"), id="btn-term-cancel", compact=True)

    def on_mount(self) -> None:
        self.query_one("#term-pick-scroll", VerticalScroll).can_focus = False
        btns = [b for b in self.query("Button") if b.display and not b.disabled]
        if btns:
            btns[0].focus()

    def on_key(self, event: events.Key) -> None:
        _handle_modal_arrow_keys(
            self, event, cancel_value=None, scroll_id="#term-pick-scroll"
        )

    @on(Button.Pressed)
    def _on_btn(self, event: Button.Pressed) -> None:
        if isinstance(event.button, ShellOptionButton):
            self.dismiss(event.button.shell)
        elif event.button.id == "btn-term-cancel":
            self.dismiss(None)
