import asyncio
import json
import re
import threading
from datetime import datetime
from pathlib import Path

from textual import events, on, work
from textual.app import App, ComposeResult
from textual.binding import Binding
from textual.containers import Horizontal, Vertical, VerticalScroll
from textual.message import Message
from textual.reactive import reactive
from textual.screen import ModalScreen, Screen
from textual.widgets import Button, Input, Label, ListItem, ListView, Markdown, Rule, Static, TextArea

import core


SIDEBAR_ITEMS = [
    ("agent", "1"),
    ("dashboard", "2"),
    ("chat", "3"),
    ("requests", "4"),
    ("tools", "5"),
    ("skills", "6"),
    ("memory", "7"),
    ("journal", "8"),
]




class WelcomeScreen(Screen):

    BINDINGS = [Binding("escape,enter,space,q", "skip", show=False)]

    DEFAULT_CSS = """
    WelcomeScreen {
        align: center middle;
        background: $background;
    }
    #welcome-text {
        color: $foreground 70%;
        text-align: center;
        opacity: 0%;
    }
    """

    def compose(self) -> ComposeResult:
        yield Static("welcome.", id="welcome-text")

    def on_mount(self) -> None:
        text = self.query_one("#welcome-text", Static)
        text.styles.animate("opacity", value=1.0, duration=0.5)
        self.set_timer(1.5, self._fade_out)
        self.set_timer(2.0, self._dismiss)

    def _fade_out(self) -> None:
        text = self.query_one("#welcome-text", Static)
        text.styles.animate("opacity", value=0.0, duration=0.5)

    def _dismiss(self) -> None:
        self.app.pop_screen()

    def action_skip(self) -> None:
        self.app.pop_screen()




_CHAT_LINE_RE = re.compile(
    r"^\[(\d{4}-\d{2}-\d{2}) (\d{2}:\d{2}) ([a-z←]+?)\s*\] (.*)$",
    re.S,
)


_STATUS_MARKER = {
    "needs-clarification": "⚠",
    "pending": "○",
    "done": "✓",
    "declined": "✗",
}
_STATUS_ORDER = {"needs-clarification": 0, "pending": 1, "done": 2, "declined": 3}


def _iso_ts(s: str) -> float:
    if not s:
        return 0.0
    try:
        return datetime.fromisoformat(s).timestamp()
    except (ValueError, TypeError):
        return 0.0


def _relative_time(iso_str: str) -> str:
    if not iso_str:
        return ""
    try:
        dt = datetime.fromisoformat(iso_str)
    except (ValueError, TypeError):
        return ""
    delta = datetime.now() - dt
    secs = int(delta.total_seconds())
    if secs < 60:
        return "now"
    if secs < 3600:
        return f"{secs // 60}m ago"
    if secs < 86400:
        return f"{secs // 3600}h ago"
    if secs < 86400 * 30:
        return f"{secs // 86400}d ago"
    return dt.strftime("%Y-%m-%d")


class ChatInput(TextArea):

    class Submitted(Message):
        def __init__(self, value: str) -> None:
            self.value = value
            super().__init__()

    def on_key(self, event: events.Key) -> None:
        if event.key in ("shift+enter", "alt+enter", "ctrl+enter"):
            self.insert("\n")
            event.prevent_default()
            event.stop()
            return

        if event.key == "enter":
            event.prevent_default()
            event.stop()
            value = self.text.strip()
            self.text = ""
            if value:
                self.post_message(self.Submitted(value))


class ChatLog(VerticalScroll):

    class BumpVisible(Message):

        def __init__(self, delta: int) -> None:
            self.delta = delta
            super().__init__()

    def on_key(self, event: events.Key) -> None:
        if event.key == "right":
            event.prevent_default()
            event.stop()
            self.post_message(self.BumpVisible(5))
        elif event.key == "left":
            event.prevent_default()
            event.stop()
            self.post_message(self.BumpVisible(-5))


def _parse_chat_entries(text: str) -> list[tuple[str, str, str, str]]:
    out: list[tuple[str, str, str, str]] = []
    current: list | None = None
    for line in text.splitlines():
        m = _CHAT_LINE_RE.match(line)
        if m:
            if current is not None:
                out.append((current[0], current[1], current[2], "\n".join(current[3]).rstrip()))
            date, time, role, content = m.groups()
            current = [date, time, role, [content]]
        else:
            if current is not None:
                current[3].append(line)
    if current is not None:
        out.append((current[0], current[1], current[2], "\n".join(current[3]).rstrip()))
    return out


class ChatDayDivider(Static):

    DEFAULT_CSS = """
    ChatDayDivider {
        height: 1;
        color: $foreground 35%;
        padding: 0;
        margin: 1 0 0 0;
        background: transparent;
    }
    """

    def __init__(self, date: str):
        super().__init__(f"--- {date} ---")


class ChatToolLine(Static):

    DEFAULT_CSS = """
    ChatToolLine {
        height: auto;
        color: $foreground 35%;
        padding: 0;
        margin: 1 0 0 0;
        background: transparent;
    }
    ChatToolLine.tool-result {
        margin: 0;
    }
    """

    def __init__(self, time: str, content: str, is_result: bool = False):
        if is_result:
            text = f"[{time} - tool] ← {content}"
        else:
            text = f"[{time} - tool] {content}"
        super().__init__(text, markup=False)
        if is_result:
            self.add_class("tool-result")


class ChatMessageLight(Horizontal):

    DEFAULT_CSS = """
    ChatMessageLight {
        height: auto;
        margin: 1 0 0 0;
        padding: 0;
        background: transparent;
    }
    ChatMessageLight > .chat-label {
        width: auto;
        height: auto;
        padding: 0;
        background: transparent;
    }
    ChatMessageLight > .chat-content {
        width: 1fr;
        height: auto;
        padding: 0;
        background: transparent;
    }
    """

    def __init__(self, time: str, role: str, content: str):
        super().__init__()
        self._time = time
        self._role = role
        self._content = content

    def compose(self) -> ComposeResult:
        yield Static(
            f"[dim]\\[{self._time}][/dim] [bold]{self._role}[/bold]: ",
            classes="chat-label",
        )
        yield Static(self._content or "", classes="chat-content", markup=False)


class ChatReasoning(Static):

    DEFAULT_CSS = """
    ChatReasoning {
        color: $foreground 35%;
        background: transparent;
        padding: 0;
        margin: 1 0 0 0;
        height: auto;
    }
    """

    def __init__(self, text: str):
        super().__init__(text.strip(), markup=False)


class ChatMessage(Horizontal):

    DEFAULT_CSS = """
    ChatMessage {
        height: auto;
        margin: 1 0 0 0;
        padding: 0;
        background: transparent;
    }
    ChatMessage > .chat-label {
        width: auto;
        height: auto;
        padding: 0;
        background: transparent;
    }
    ChatMessage > Markdown {
        width: 1fr;
        margin: 0;
        padding: 0;
        background: transparent;
    }
    """

    def __init__(self, time: str, role: str, content: str):
        super().__init__()
        self._time = time
        self._role = role
        self._content = content

    def compose(self) -> ComposeResult:
        yield Static(
            f"[dim]\\[{self._time}][/dim] [bold]{self._role}[/bold]: ",
            classes="chat-label",
        )
        yield Markdown(self._content or "")


class ChatView(Vertical):

    DEFAULT_CSS = """
    ChatView {
        layout: vertical;
        padding: 1 2;
        overflow-x: hidden;
    }
    #chat-log {
        height: 1fr;
        border: none;
        padding: 0;
        background: transparent;
        overflow-x: hidden;
        scrollbar-size-horizontal: 0;
        scrollbar-size-vertical: 1;
        scrollbar-color: $foreground 20%;
        scrollbar-color-hover: $foreground 35%;
        scrollbar-color-active: $foreground 50%;
        scrollbar-background: transparent;
        scrollbar-background-hover: transparent;
        scrollbar-background-active: transparent;
    }
    #chat-input {
        height: auto;
        max-height: 6;
        min-height: 1;
        border: none;
        padding: 0;
        background: transparent;
        margin-top: 1;
        overflow-x: hidden;
        scrollbar-size: 0 0;
    }
    #chat-input > .text-area--cursor-line { background: transparent; }
    #chat-history-hint {
        height: 1;
        layout: horizontal;
        background: transparent;
        padding: 0;
    }
    #chat-history-hint > Rule {
        width: 1fr;
        height: 1;
        color: $foreground 20%;
        margin: 0;
        padding: 0;
        background: transparent;
    }
    #chat-history-hint-count {
        width: auto;
        height: 1;
        color: $foreground 20%;
        padding: 0 1;
        background: transparent;
    }
    #chat-metric {
        height: 1;
        color: $foreground 35%;
        padding: 0;
        margin-top: 1;
    }
    """

    DEFAULT_VISIBLE = 20
    BUMP_STEP = 5
    MIN_VISIBLE = 5

    _last_date: str | None = None
    _zen_mode: bool = False

    def __init__(self, **kwargs) -> None:
        super().__init__(**kwargs)
        self._all_entries: list[tuple[str, str, str, str]] = []
        self._visible_count: int = self.DEFAULT_VISIBLE

    def compose(self) -> ComposeResult:
        yield ChatLog(id="chat-log")
        with Horizontal(id="chat-history-hint"):
            yield Rule(orientation="horizontal")
            yield Static("", id="chat-history-hint-count")
            yield Rule(orientation="horizontal")
        yield ChatInput(id="chat-input")
        yield Static("", id="chat-metric")

    def on_mount(self) -> None:
        log = self.query_one("#chat-log", ChatLog)
        existing = core.load_chat_text()
        self._all_entries = list(_parse_chat_entries(existing))
        self._mount_visible(log, scroll_to_end=True)
        self.query_one("#chat-input", ChatInput).focus()

    def on_chat_log_bump_visible(self, message: "ChatLog.BumpVisible") -> None:
        message.stop()
        new_count = self._visible_count + message.delta
        new_count = max(self.MIN_VISIBLE, min(new_count, len(self._all_entries) or self.MIN_VISIBLE))
        if new_count == self._visible_count:
            self._refresh_hint()
            return
        self._visible_count = new_count
        log = self.query_one("#chat-log", ChatLog)
        self._mount_visible(log, anchor_to_oldest=(message.delta > 0))

    def _mount_visible(
        self,
        log: ChatLog,
        scroll_to_end: bool = False,
        anchor_to_oldest: bool = False,
    ) -> None:
        log.remove_children()
        self._last_date = None
        start = max(0, len(self._all_entries) - self._visible_count)
        for date, time, role, content in self._all_entries[start:]:
            self._maybe_mount_day_divider(log, date)
            self._mount_entry(log, time, role, content)
        self._refresh_hint()

        def settle() -> None:
            if scroll_to_end:
                log.scroll_end(animate=False)
            elif anchor_to_oldest and log.children:
                log.scroll_home(animate=False)

        self.call_after_refresh(settle)

    def _refresh_hint(self) -> None:
        try:
            count = self.query_one("#chat-history-hint-count", Static)
        except Exception:
            return
        total = len(self._all_entries)
        shown = min(self._visible_count, total)
        count.update(f"{shown} / {total}")

    def _build_entry_widget(self, time: str, role: str, content: str):
        if role == "user":
            return ChatMessageLight(time, core.USER_NAME, content)
        if role == "asst":
            return ChatMessage(time, core.AGENT_NAME, content)
        if role == "tool":
            if self._zen_mode:
                content = self._zen_tool_call_summary(content)
            return ChatToolLine(time, content, is_result=False)
        if role == "←":
            if self._zen_mode:
                content = content[:40] + ("…" if len(content) > 40 else "")
            return ChatToolLine(time, content, is_result=True)
        return None

    def _zen_tool_call_summary(self, content: str) -> str:
        parts = content.split(": ", 1)
        if len(parts) != 2:
            return content
        name, args_str = parts
        try:
            args = json.loads(args_str)
        except json.JSONDecodeError:
            return name
        if name == "terminal":
            return f"{name}: {(args.get('command') or '')[:60]}"
        if name == "web_search":
            return f'{name}: "{(args.get("query") or "")[:60]}"'
        if name == "fetch_url":
            return f"{name}: {(args.get('url') or '')[:60]}"
        if name == "helper":
            return f'{name}: "{(args.get("task") or "")[:60]}"'
        return name

    def _maybe_mount_day_divider(self, log: ChatLog, date: str) -> None:
        if date != self._last_date:
            log.mount(ChatDayDivider(date))
            self._last_date = date

    def _mount_entry(self, log: ChatLog, time: str, role: str, content: str) -> None:
        w = self._build_entry_widget(time, role, content)
        if w is not None:
            log.mount(w)

    def post_message_now(self, role: str, content: str) -> None:
        log = self.query_one("#chat-log", ChatLog)
        now = datetime.now()
        date = now.strftime("%Y-%m-%d")
        time = now.strftime("%H:%M")
        self._maybe_mount_day_divider(log, date)
        self._mount_entry(log, time, role, content)
        self._all_entries.append((date, time, role, content))
        self.call_after_refresh(lambda: log.scroll_end(animate=False))

    def post_reasoning_now(self, text: str) -> None:
        if self._zen_mode:
            return
        if not text or not text.strip():
            return
        log = self.query_one("#chat-log", ChatLog)
        log.mount(ChatReasoning(text))
        self.call_after_refresh(lambda: log.scroll_end(animate=False))

    def post_dim(self, text: str) -> None:
        log = self.query_one("#chat-log", ChatLog)
        safe = text.replace("[", r"\[")
        log.mount(Static(f"[dim]  {safe}[/dim]"))
        self.call_after_refresh(lambda: log.scroll_end(animate=False))

    def set_metric(self, text: str) -> None:
        self.query_one("#chat-metric", Static).update(text)




class PlaceholderView(Vertical):

    DEFAULT_CSS = """
    PlaceholderView {
        align: center middle;
        background: transparent;
    }
    .placeholder-text {
        color: $foreground 35%;
        text-align: center;
        text-style: italic;
    }
    """

    def __init__(self, name: str):
        super().__init__()
        self._tab_name = name

    def compose(self) -> ComposeResult:
        yield Static("—", classes="placeholder-text")




class MemoryView(Horizontal):

    DEFAULT_CSS = """
    MemoryView {
        layout: horizontal;
        padding: 1 2;
        background: transparent;
    }
    .memory-col {
        width: 1fr;
        padding: 0 1;
        background: transparent;
    }
    .memory-header {
        height: 1;
        color: $foreground 55%;
        text-style: bold;
        margin-bottom: 1;
    }
    .memory-scroll {
        background: transparent;
        height: 1fr;
        scrollbar-size-vertical: 1;
        scrollbar-size-horizontal: 0;
        scrollbar-color: $foreground 20%;
        scrollbar-color-hover: $foreground 35%;
        scrollbar-color-active: $foreground 50%;
        scrollbar-background: transparent;
        scrollbar-background-hover: transparent;
        scrollbar-background-active: transparent;
        overflow-x: hidden;
    }
    .memory-content {
        background: transparent;
        padding: 0;
    }
    """

    def compose(self) -> ComposeResult:
        for filename in ("self.md", "user.md"):
            slug = filename.replace(".md", "")
            with Vertical(classes="memory-col"):
                yield Static(filename, classes="memory-header")
                with VerticalScroll(classes="memory-scroll"):
                    yield Static("", classes="memory-content", id=f"memory-content-{slug}")

    def on_mount(self) -> None:
        self.refresh_data()

    def refresh_data(self) -> None:
        for filename in ("self.md", "user.md"):
            slug = filename.replace(".md", "")
            path = core.MEMORY_DIR / filename
            try:
                text = path.read_text() if path.exists() else ""
            except OSError:
                text = ""
            widget = self.query_one(f"#memory-content-{slug}", Static)
            safe = text.strip().replace("[", r"\[")
            widget.update(safe or "[italic dim]—[/italic dim]")




class JournalView(Vertical):

    DEFAULT_CSS = """
    JournalView {
        layout: vertical;
        padding: 1 2;
        background: transparent;
    }
    #journal-search {
        height: 1;
        border: none;
        padding: 0;
        background: transparent;
        margin-bottom: 1;
    }
    #journal-body {
        layout: horizontal;
        height: 1fr;
        background: transparent;
    }
    #journal-dates {
        width: 14;
        background: transparent;
        border: none;
        padding: 0;
        scrollbar-size-vertical: 1;
        scrollbar-color: $foreground 20%;
        scrollbar-background: transparent;
    }
    #journal-content-scroll {
        width: 1fr;
        padding: 0 1 0 2;
        background: transparent;
        height: 1fr;
        scrollbar-size-vertical: 1;
        scrollbar-size-horizontal: 0;
        scrollbar-color: $foreground 20%;
        scrollbar-color-hover: $foreground 35%;
        scrollbar-color-active: $foreground 50%;
        scrollbar-background: transparent;
        overflow-x: hidden;
    }
    #journal-content {
        background: transparent;
        padding: 0;
    }
    #journal-empty {
        height: 1fr;
        width: 1fr;
        color: $foreground 35%;
        text-style: italic;
        content-align: center middle;
        background: transparent;
    }
    """

    def __init__(self, **kwargs):
        super().__init__(**kwargs)
        self._all_dates: list[str] = []
        self._cached_text: dict[str, str] = {}
        self._filtered: list[str] = []

    def compose(self) -> ComposeResult:
        yield Input(placeholder="search…", id="journal-search")
        with Horizontal(id="journal-body"):
            yield ListView(id="journal-dates")
            with VerticalScroll(id="journal-content-scroll"):
                yield Markdown(id="journal-content")
        yield Static("—", id="journal-empty")

    def on_mount(self) -> None:
        self.refresh_data()

    def refresh_data(self) -> None:
        self._cached_text = {}
        self._scan()
        has_data = bool(self._all_dates)
        self.query_one("#journal-search", Input).display = has_data
        self.query_one("#journal-body", Horizontal).display = has_data
        self.query_one("#journal-empty", Static).display = not has_data
        if not has_data:
            return
        self._filtered = list(self._all_dates)
        self._rebuild_list()
        dates_list = self.query_one("#journal-dates", ListView)
        dates_list.index = len(self._filtered) - 1
        dates_list.focus()

    def _scan(self) -> None:
        if not core.JOURNAL_DIR.exists():
            self._all_dates = []
            return
        files = sorted(core.JOURNAL_DIR.glob("*.md"))
        self._all_dates = [p.stem for p in files]
        for p in files:
            try:
                self._cached_text[p.stem] = p.read_text()
            except OSError:
                self._cached_text[p.stem] = ""

    def _rebuild_list(self) -> None:
        dates_list = self.query_one("#journal-dates", ListView)
        dates_list.clear()
        for date in self._filtered:
            dates_list.append(ListItem(Label(date)))

    def _apply_filter(self, query: str) -> None:
        q = query.strip().lower()
        if not q:
            self._filtered = list(self._all_dates)
        else:
            self._filtered = [
                d for d in self._all_dates
                if q in self._cached_text.get(d, "").lower()
            ]
        self._rebuild_list()
        if self._filtered:
            dates_list = self.query_one("#journal-dates", ListView)
            dates_list.index = len(self._filtered) - 1
        else:
            content = self.query_one("#journal-content", Markdown)
            content.update("")

    @on(Input.Changed, "#journal-search")
    def on_search_change(self, event: Input.Changed) -> None:
        self._apply_filter(event.value)

    @on(ListView.Highlighted, "#journal-dates")
    def on_date_highlight(self, event: ListView.Highlighted) -> None:
        if event.item is None:
            return
        dates_list = self.query_one("#journal-dates", ListView)
        idx = dates_list.index
        if idx is None or idx >= len(self._filtered):
            return
        date = self._filtered[idx]
        text = self._cached_text.get(date, "")
        content = self.query_one("#journal-content", Markdown)
        content.update(text if text.strip() else "")
        scroll = self.query_one("#journal-content-scroll", VerticalScroll)
        scroll.scroll_home(animate=False)




class RequestDetailScreen(ModalScreen):

    BINDINGS = [
        Binding("escape", "dismiss", show=False),
        Binding("q", "dismiss", show=False),
    ]

    DEFAULT_CSS = """
    RequestDetailScreen {
        align: center middle;
        background: $background 70%;
    }
    #detail-box {
        width: 80%;
        max-width: 100;
        height: 80%;
        background: $background;
        padding: 1 2;
    }
    #detail-header {
        height: 1;
        color: $foreground;
    }
    #detail-meta {
        height: 1;
        color: $foreground 55%;
        margin-bottom: 1;
    }
    #detail-scroll {
        height: 1fr;
        background: transparent;
        scrollbar-size-vertical: 1;
        scrollbar-size-horizontal: 0;
        scrollbar-color: $foreground 20%;
        scrollbar-color-hover: $foreground 35%;
        scrollbar-color-active: $foreground 50%;
        scrollbar-background: transparent;
        overflow-x: hidden;
    }
    #detail-body {
        background: transparent;
        padding: 0;
    }
    #detail-hint {
        height: 1;
        color: $foreground 35%;
        text-align: center;
        margin-top: 1;
    }
    """

    def __init__(self, req: dict):
        super().__init__()
        self._req = req

    def compose(self) -> ComposeResult:
        with Vertical(id="detail-box"):
            yield Static(
                f"[bold]{self._req['id']}[/bold]  [dim]{self._req['status']}[/dim]",
                id="detail-header",
            )
            created = self._req.get("created", "") or "—"
            updated = self._req.get("updated", "") or "—"
            yield Static(f"created {created}  ·  updated {updated}", id="detail-meta")
            with VerticalScroll(id="detail-scroll"):
                body = self._req.get("body", "") or ""
                yield Markdown(body, id="detail-body")
            yield Static("esc to close", id="detail-hint")

    def action_dismiss(self) -> None:
        self.dismiss()


class RequestsView(Vertical):

    DEFAULT_CSS = """
    RequestsView {
        layout: vertical;
        padding: 1 2;
        background: transparent;
    }
    #requests-list {
        background: transparent;
        border: none;
        padding: 0;
        height: 1fr;
        scrollbar-size-vertical: 1;
        scrollbar-size-horizontal: 0;
        scrollbar-color: $foreground 20%;
        scrollbar-color-hover: $foreground 35%;
        scrollbar-color-active: $foreground 50%;
        scrollbar-background: transparent;
        overflow-x: hidden;
    }
    #requests-empty {
        height: 1fr;
        width: 1fr;
        color: $foreground 35%;
        text-style: italic;
        content-align: center middle;
        background: transparent;
    }
    """

    def __init__(self, **kwargs):
        super().__init__(**kwargs)
        self._reqs: list[dict] = []

    def compose(self) -> ComposeResult:
        yield ListView(id="requests-list")
        yield Static("—", id="requests-empty")

    def on_mount(self) -> None:
        self.refresh_data()

    def refresh_data(self) -> None:
        self._reqs = self._load_sorted()
        list_view = self.query_one("#requests-list", ListView)
        empty = self.query_one("#requests-empty", Static)
        list_view.clear()
        for r in self._reqs:
            list_view.append(ListItem(Label(self._format_row(r))))
        list_view.display = bool(self._reqs)
        empty.display = not self._reqs

    def _load_sorted(self) -> list[dict]:
        reqs = core.list_requests()
        return sorted(
            reqs,
            key=lambda r: (
                _STATUS_ORDER.get(r.get("status", ""), 99),
                -_iso_ts(r.get("updated", "")),
            ),
        )

    def _format_row(self, r: dict) -> str:
        marker = _STATUS_MARKER.get(r.get("status", ""), "·")
        rid = r.get("id", "—")
        title = r.get("title") or rid
        when = _relative_time(r.get("updated", ""))
        when_part = f"    [dim]{when}[/dim]" if when else ""
        return f"{marker} {rid} — {title}{when_part}"

    @on(ListView.Selected, "#requests-list")
    def on_request_selected(self, event: ListView.Selected) -> None:
        list_view = self.query_one("#requests-list", ListView)
        idx = list_view.index
        if idx is None or idx >= len(self._reqs):
            return
        self.app.push_screen(RequestDetailScreen(self._reqs[idx]))




def _tool_action_text(name: str, args: dict) -> str:
    if name == "terminal":
        cmd = (args.get("command") or "").strip()
        return f"running {cmd}"
    if name == "web_search":
        q = (args.get("query") or "").strip()
        return f"searching for {q}"
    if name == "fetch_url":
        return f"reading {(args.get('url') or '').strip()}"
    if name == "helper":
        task = (args.get("task") or "").strip()
        return f"helper: {task[:60]}"
    return f"calling {name}"


class AgentView(Vertical):

    DEFAULT_CSS = """
    AgentView {
        layout: vertical;
        padding: 1 2;
        background: transparent;
    }
    #agent-state {
        height: 1;
        color: $foreground;
        background: transparent;
        margin-bottom: 1;
    }
    #agent-state-rule {
        height: 1;
        color: $foreground 20%;
        margin-bottom: 1;
    }
    #agent-events-scroll {
        height: 1fr;
        background: transparent;
        padding: 0;
        scrollbar-size-vertical: 1;
        scrollbar-size-horizontal: 0;
        scrollbar-color: $foreground 20%;
        scrollbar-color-hover: $foreground 35%;
        scrollbar-color-active: $foreground 50%;
        scrollbar-background: transparent;
        overflow-x: hidden;
    }
    .agent-event {
        height: auto;
        color: $foreground 55%;
        background: transparent;
        padding: 0;
    }
    """

    def compose(self) -> ComposeResult:
        yield Static("idle", id="agent-state")
        yield Static("─" * 200, id="agent-state-rule")
        yield VerticalScroll(id="agent-events-scroll")

    def on_mount(self) -> None:
        self.append_to_timeline("session start")


    def set_state(self, text: str) -> None:
        self.query_one("#agent-state", Static).update(text)

    def set_idle(self) -> None:
        self.set_state("idle")


    def append_to_timeline(self, action: str) -> None:
        now = datetime.now().strftime("%H:%M")
        log = self.query_one("#agent-events-scroll", VerticalScroll)
        try:
            at_bottom = log.scroll_offset.y >= log.max_scroll_y - 1
        except AttributeError:
            at_bottom = True
        log.mount(Static(f"{now}  {action}", classes="agent-event", markup=False))
        if at_bottom:
            self.call_after_refresh(lambda: log.scroll_end(animate=False))

    def transition(self, action: str) -> None:
        self.set_state(action)
        self.append_to_timeline(action)




def _humanize_tokens(n: int) -> str:
    if n < 1000:
        return str(n)
    if n < 1_000_000:
        return f"{n / 1000:.1f}k"
    return f"{n / 1_000_000:.2f}M"


def _humanize_bytes(n: int) -> str:
    if n < 1024:
        return f"{n} B"
    if n < 1024 * 1024:
        return f"{n / 1024:.1f} KB"
    return f"{n / (1024 * 1024):.1f} MB"


def _humanize_uptime(start: datetime) -> str:
    secs = int((datetime.now() - start).total_seconds())
    if secs < 60:
        return f"{secs}s"
    m = secs // 60
    if m < 60:
        return f"{m}m"
    h = m // 60
    m %= 60
    return f"{h}h {m}m"


class DashboardView(Vertical):

    DEFAULT_CSS = """
    DashboardView {
        layout: vertical;
        padding: 1 2;
        background: transparent;
    }
    #dashboard-scroll {
        height: 1fr;
        background: transparent;
        scrollbar-size-vertical: 1;
        scrollbar-size-horizontal: 0;
        scrollbar-color: $foreground 20%;
        scrollbar-color-hover: $foreground 35%;
        scrollbar-background: transparent;
        overflow-x: hidden;
    }
    #dashboard-content {
        background: transparent;
        padding: 0;
        margin-top: 1;
    }
    .dash-section {
        color: #9a905a;
        text-style: bold;
        height: 1;
        margin: 1 0 0 0;
        background: transparent;
    }
    #cfg-setup-banner {
        color: #9a905a;
        height: auto;
        margin: 0 0 1 0;
        background: transparent;
    }
    .cfg-label {
        color: $foreground 55%;
        height: 1;
        margin-top: 1;
        background: transparent;
    }
    .cfg-line {
        height: 3;
        border: none;
        padding: 0;
        background: $foreground 5%;
        scrollbar-size: 0 0;
    }
    .cfg-area {
        height: 6;
        border: none;
        padding: 0;
        background: $foreground 5%;
        scrollbar-size-vertical: 1;
        scrollbar-size-horizontal: 0;
    }
    #cfg-save {
        margin-top: 1;
        border: none;
        min-width: 16;
        height: 1;
        background: #7a9a85 40%;
        color: $foreground;
    }
    #cfg-save:hover { background: #7a9a85 60%; }
    #cfg-status {
        height: auto;
        color: $foreground 55%;
        margin-top: 1;
        background: transparent;
    }
    #dash-rule { color: $foreground 20%; margin-top: 1; }
    """

    REFRESH_SEC = 10.0

    def compose(self) -> ComposeResult:
        with VerticalScroll(id="dashboard-scroll"):
            yield Static("", id="cfg-setup-banner")
            yield Static("settings", classes="dash-section")
            yield Label("agent name  (e.g. Aria)", classes="cfg-label")
            yield TextArea(id="cfg-agent-name", classes="cfg-line")
            yield Label("your name  (what the agent calls you)", classes="cfg-label")
            yield TextArea(id="cfg-user-name", classes="cfg-line")
            yield Label("api base url  (e.g. http://localhost:8080)", classes="cfg-label")
            yield TextArea(id="cfg-base-url", classes="cfg-line")
            yield Label("api key  (not-needed for most local servers)", classes="cfg-label")
            yield TextArea(id="cfg-api-key", classes="cfg-line")
            yield Label("model  (e.g. local)", classes="cfg-label")
            yield TextArea(id="cfg-model", classes="cfg-line")
            yield Label("persona (prompts/persona.md)", classes="cfg-label")
            yield TextArea(id="cfg-persona", classes="cfg-area")
            yield Label("environment (prompts/environment.md)", classes="cfg-label")
            yield TextArea(id="cfg-environment", classes="cfg-area")
            yield Button("save settings", id="cfg-save")
            yield Static("", id="cfg-status")
            yield Rule(id="dash-rule")
            yield Static("stats", classes="dash-section")
            yield Static("", id="dashboard-content")

    def on_mount(self) -> None:
        self._load_form()
        self._refresh()
        self.set_interval(self.REFRESH_SEC, self._refresh)


    def _prompt_text(self, name: str) -> str:
        try:
            return (core.PROMPTS_DIR / name).read_text()
        except OSError:
            return ""

    def _line(self, wid: str) -> str:
        t = self.query_one(wid, TextArea).text.strip()
        return t.splitlines()[0].strip() if t else ""

    def _load_form(self) -> None:
        cfg = core.CONFIG
        api = cfg.get("api", {})
        self.query_one("#cfg-agent-name", TextArea).text = cfg.get("agent_name", "") or ""
        self.query_one("#cfg-user-name", TextArea).text = cfg.get("user_name", "") or ""
        self.query_one("#cfg-base-url", TextArea).text = api.get("base_url", "") or ""
        self.query_one("#cfg-api-key", TextArea).text = api.get("api_key", "") or ""
        self.query_one("#cfg-model", TextArea).text = api.get("model", "") or ""
        self.query_one("#cfg-persona", TextArea).text = self._prompt_text("persona.md")
        self.query_one("#cfg-environment", TextArea).text = self._prompt_text("environment.md")
        banner = self.query_one("#cfg-setup-banner", Static)
        if not core.is_configured():
            banner.update(
                "[b]setup[/b]  give the agent a name and point it at your model, "
                "then save. changes apply right away."
            )
            banner.display = True
        else:
            banner.display = False

    @on(Button.Pressed, "#cfg-save")
    def _on_save(self, event: Button.Pressed) -> None:
        status = self.query_one("#cfg-status", Static)
        cfg = json.loads(json.dumps(core.CONFIG))
        cfg["agent_name"] = self._line("#cfg-agent-name")
        cfg["user_name"] = self._line("#cfg-user-name")
        cfg.setdefault("api", {})
        cfg["api"]["base_url"] = self._line("#cfg-base-url") or "http://localhost:8080"
        cfg["api"]["api_key"] = self._line("#cfg-api-key") or "not-needed"
        cfg["api"]["model"] = self._line("#cfg-model") or "local"
        try:
            (core.PROMPTS_DIR / "persona.md").write_text(self.query_one("#cfg-persona", TextArea).text)
            (core.PROMPTS_DIR / "environment.md").write_text(self.query_one("#cfg-environment", TextArea).text)
        except OSError as e:
            status.update(f"[#9a7a8a]prompt write failed: {e}[/#9a7a8a]")
            return
        core.save_config(cfg)
        core.apply_config(cfg)
        try:
            self.app._refresh_identity()
        except Exception:
            pass
        ts = datetime.now().strftime("%H:%M:%S")
        status.update(
            f"[#7a9a85]saved {ts}.[/#7a9a85] api and names are live; "
            "persona/environment apply on /clear or restart."
        )
        self.set_timer(4.0, self._clear_status)
        self.query_one("#cfg-setup-banner", Static).display = False

    def _clear_status(self) -> None:
        try:
            self.query_one("#cfg-status", Static).update("")
        except Exception:
            pass

    def _refresh(self) -> None:
        try:
            snap = core.dashboard_snapshot()
        except Exception as e:
            self.query_one("#dashboard-content", Static).update(f"[italic dim]snapshot failed: {e}[/italic dim]")
            return
        text = self._format(snap)
        self.query_one("#dashboard-content", Static).update(text)

    def _format(self, snap: dict) -> str:
        sess = self.app._session_start_stats
        total_tokens = snap["total_prompt_tokens"] + snap["total_completion_tokens"]
        sess_tokens = total_tokens - (
            sess.get("total_prompt_tokens", 0) + sess.get("total_completion_tokens", 0)
        )
        sess_turns = snap["total_turns"] - sess.get("total_turns", 0)

        lines: list[str] = []
        lines.append(
            f"[bold]tokens[/bold]    "
            f"session: {_humanize_tokens(sess_tokens)} ({sess_turns} turns) · "
            f"all-time: {_humanize_tokens(total_tokens)} ({snap['total_turns']} turns)"
        )

        r = snap["requests"]
        parts = [f"{k}: {r[k]}" for k in ("needs-clarification", "pending", "done", "declined") if r.get(k)]
        req_str = " | ".join(parts) if parts else "[dim]none[/dim]"
        lines.append(f"[bold]requests[/bold]  {req_str}")

        s = snap["skills"]
        lines.append(f"[bold]skills[/bold]    {s['count']} across {s['categories']} categor{'y' if s['categories'] == 1 else 'ies'}")

        j = snap["journal"]
        if j["last_date"]:
            lines.append(f"[bold]journal[/bold]   {j['count']} entr{'y' if j['count'] == 1 else 'ies'}, last: {j['last_date']}")
        else:
            lines.append(f"[bold]journal[/bold]   [dim]none yet[/dim]")

        m = snap["memory"]
        lines.append(
            f"[bold]memory[/bold]    "
            f"self.md: {_humanize_bytes(m.get('self.md', 0))} · user.md: {_humanize_bytes(m.get('user.md', 0))}"
        )

        lines.append(f"[bold]uptime[/bold]    {_humanize_uptime(self.app._tui_start)}")

        comp = snap.get("compaction", {})
        comp_count = comp.get("count", 0)
        last_at = comp.get("last_at")
        if last_at:
            lines.append(f"[bold]compaction[/bold] last: {last_at} · {comp_count} total")
        else:
            lines.append(f"[bold]compaction[/bold] [dim]never[/dim]")

        if snap["brain_alive"]:
            lines.append(f"[bold]brain[/bold]     [#7a9a85]✓ alive[/#7a9a85]")
        else:
            lines.append(f"[bold]brain[/bold]     [#9a7a8a]✗ offline[/#9a7a8a]")

        return "\n\n".join(lines)




class ToolsView(Vertical):

    DEFAULT_CSS = """
    ToolsView {
        layout: vertical;
        padding: 1 2;
        background: transparent;
    }
    #tools-scroll {
        height: 1fr;
        background: transparent;
        scrollbar-size-vertical: 1;
        scrollbar-size-horizontal: 0;
        scrollbar-color: $foreground 20%;
        scrollbar-color-hover: $foreground 35%;
        scrollbar-color-active: $foreground 50%;
        scrollbar-background: transparent;
        overflow-x: hidden;
    }
    .tool-entry {
        height: auto;
        margin-bottom: 2;
        background: transparent;
        padding: 0;
    }
    .tool-name {
        color: $foreground;
        text-style: bold;
        padding: 0;
        background: transparent;
    }
    .tool-desc {
        color: $foreground 55%;
        padding: 0 0 0 2;
        margin-top: 1;
        background: transparent;
    }
    .tool-params-label {
        color: $foreground 55%;
        padding: 1 0 0 2;
        background: transparent;
    }
    .tool-param {
        color: $foreground 35%;
        padding: 0 0 0 4;
        background: transparent;
    }
    """

    def compose(self) -> ComposeResult:
        with VerticalScroll(id="tools-scroll"):
            for tool in core.TOOLS:
                fn = tool.get("function", {})
                name = fn.get("name", "?")
                desc = fn.get("description", "")
                params = fn.get("parameters", {}).get("properties", {})
                with Vertical(classes="tool-entry"):
                    yield Static(name, classes="tool-name")
                    if desc:
                        yield Static(desc, classes="tool-desc")
                    if params:
                        yield Static("parameters:", classes="tool-params-label")
                        for pname, pinfo in params.items():
                            ptype = pinfo.get("type", "?")
                            pdesc = pinfo.get("description", "")
                            line = f"{pname} ({ptype})"
                            if pdesc:
                                line += f" — {pdesc}"
                            yield Static(line, classes="tool-param")




class SkillsView(Vertical):

    DEFAULT_CSS = """
    SkillsView {
        layout: vertical;
        padding: 1 2;
        background: transparent;
    }
    #skills-body {
        layout: horizontal;
        height: 1fr;
        background: transparent;
    }
    #skills-list {
        width: 28;
        background: transparent;
        border: none;
        padding: 0;
        scrollbar-size-vertical: 1;
        scrollbar-color: $foreground 20%;
        scrollbar-background: transparent;
    }
    #skills-content-scroll {
        width: 1fr;
        padding: 0 1 0 2;
        background: transparent;
        height: 1fr;
        scrollbar-size-vertical: 1;
        scrollbar-size-horizontal: 0;
        scrollbar-color: $foreground 20%;
        scrollbar-color-hover: $foreground 35%;
        scrollbar-color-active: $foreground 50%;
        scrollbar-background: transparent;
        overflow-x: hidden;
    }
    #skills-content {
        background: transparent;
        padding: 0;
    }
    #skills-empty {
        height: 1fr;
        width: 1fr;
        color: $foreground 35%;
        text-style: italic;
        content-align: center middle;
        background: transparent;
    }
    """

    def __init__(self, **kwargs):
        super().__init__(**kwargs)
        self._skills: list[tuple[str, str, str, str]] = []

    def compose(self) -> ComposeResult:
        with Horizontal(id="skills-body"):
            yield ListView(id="skills-list")
            with VerticalScroll(id="skills-content-scroll"):
                yield Markdown(id="skills-content")
        yield Static("—", id="skills-empty")

    def on_mount(self) -> None:
        self.refresh_data()

    def refresh_data(self) -> None:
        self._skills = []
        self._scan()
        has_data = bool(self._skills)
        self.query_one("#skills-body", Horizontal).display = has_data
        self.query_one("#skills-empty", Static).display = not has_data
        if not has_data:
            return
        skills_list = self.query_one("#skills-list", ListView)
        skills_list.clear()
        for label, _, _, _ in self._skills:
            skills_list.append(ListItem(Label(label)))
        skills_list.index = 0
        skills_list.focus()

    def _scan(self) -> None:
        if not core.SKILLS_DIR.exists():
            return
        for cat_dir in sorted(core.SKILLS_DIR.iterdir()):
            if not cat_dir.is_dir():
                continue
            for skill_dir in sorted(cat_dir.iterdir()):
                if not skill_dir.is_dir():
                    continue
                skill_md = skill_dir / "SKILL.md"
                if not skill_md.exists():
                    continue
                try:
                    text = skill_md.read_text(encoding="utf-8")
                except OSError:
                    continue
                meta = core._parse_frontmatter(text)
                body = ""
                if text.startswith("---\n"):
                    end = text.find("\n---", 4)
                    if end != -1:
                        body = text[end + 4:].lstrip("\n")
                label = f"{cat_dir.name}/{skill_dir.name}"
                name = meta.get("name", skill_dir.name)
                desc = meta.get("description", "")
                self._skills.append((label, name, desc, body))

    @on(ListView.Highlighted, "#skills-list")
    def on_skill_highlight(self, event: ListView.Highlighted) -> None:
        if event.item is None:
            return
        skills_list = self.query_one("#skills-list", ListView)
        idx = skills_list.index
        if idx is None or idx >= len(self._skills):
            return
        _, _, desc, body = self._skills[idx]
        md_source = body
        if desc:
            md_source = f"*{desc}*\n\n{body}" if body else f"*{desc}*"
        content = self.query_one("#skills-content", Markdown)
        content.update(md_source or "")
        scroll = self.query_one("#skills-content-scroll", VerticalScroll)
        scroll.scroll_home(animate=False)




class AgentApp(App):
    CSS = """
    Screen { layout: horizontal; background: $background; }
    #sidebar {
        width: 18;
        padding: 2 0 0 2;
        background: transparent;
    }
    #sidebar-list {
        padding: 0;
        background: transparent;
        border: none;
    }
    ListView {
        background: transparent;
        border: none;
    }
    ListView > ListItem {
        background: transparent;
        padding: 0 1 0 2;
        color: $foreground 55%;
    }
    ListView > ListItem.--highlight {
        background: transparent;
        border-left: outer $accent;
        text-style: bold;
        color: $foreground;
    }
    ListView:focus > ListItem.--highlight {
        background: transparent;
        border-left: outer $accent;
    }
    #content {
        padding: 0;
        width: 1fr;
        background: transparent;
    }
    Input {
        background: transparent;
    }

    /* --- Markdown (zen palette) ---------------------------------------- */
    Markdown {
        background: transparent;
        padding: 0;
        border: none;
    }
    MarkdownH1 {
        color: #9a905a;
        text-style: bold;
        background: transparent;
        border: none;
        padding: 1 0 0 0;
        margin: 0;
    }
    MarkdownH2 {
        color: #7a9a85;
        text-style: bold;
        background: transparent;
        border: none;
        padding: 1 0 0 0;
        margin: 0;
    }
    MarkdownH3 {
        color: #7a9999;
        text-style: bold;
        background: transparent;
        border: none;
        padding: 1 0 0 0;
        margin: 0;
    }
    MarkdownH4 {
        color: $foreground;
        text-style: bold;
        background: transparent;
        border: none;
        padding: 1 0 0 0;
        margin: 0;
    }
    MarkdownH5 {
        color: $foreground 55%;
        text-style: italic;
        background: transparent;
        border: none;
        padding: 0;
        margin: 0;
    }
    MarkdownH6 {
        color: $foreground 35%;
        text-style: italic;
        background: transparent;
        border: none;
        padding: 0;
        margin: 0;
    }
    MarkdownFence {
        color: #7a9999;
        background: transparent;
        border: none;
        padding: 1 2;
        margin: 1 0;
    }
    MarkdownBlockQuote {
        color: #9a7a8a;
        text-style: italic;
        background: transparent;
        border-left: outer #9a7a8a;
        padding: 0 0 0 2;
    }
    MarkdownBulletList, MarkdownOrderedList {
        background: transparent;
        margin: 0;
        padding: 0;
    }
    MarkdownListItem {
        background: transparent;
        margin: 0;
        padding: 0;
    }
    MarkdownHorizontalRule {
        color: $foreground 20%;
        background: transparent;
    }
    MarkdownTable, MarkdownTBody, MarkdownTHead {
        background: transparent;
    }
    MarkdownParagraph {
        background: transparent;
        padding: 0;
        margin: 0;
    }
    /* Inline component classes inside MarkdownBlock subclasses */
    MarkdownBlock > .code_inline {
        color: #7a9999;
        background: transparent;
        text-style: bold;
    }
    MarkdownBlock > .em {
        text-style: italic;
    }
    MarkdownBlock > .strong {
        text-style: bold;
    }
    MarkdownBlock > .s {
        text-style: strike;
    }
    """

    BINDINGS = [
        Binding("ctrl+c", "quit", "quit", show=False),
        Binding("q", "quit", "quit"),
        Binding("1", "select_tab(0)", show=False),
        Binding("2", "select_tab(1)", show=False),
        Binding("3", "select_tab(2)", show=False),
        Binding("4", "select_tab(3)", show=False),
        Binding("5", "select_tab(4)", show=False),
        Binding("6", "select_tab(5)", show=False),
        Binding("7", "select_tab(6)", show=False),
        Binding("8", "select_tab(7)", show=False),
        Binding("escape", "interrupt", show=False),
    ]

    current_tab = reactive("chat")

    def __init__(self):
        super().__init__()
        saved = core.load_messages()
        if saved:
            self.messages: list[dict] = saved
        else:
            self.messages: list[dict] = [{"role": "system", "content": core.SYSTEM_PROMPT}]
            if core.BIBLE_MODE:
                try:
                    core.regenerate_bible()
                    self.messages.append(core.bible_load_instruction())
                except Exception:
                    pass
        self._tool_iters_since_reflection = 0
        self._streaming_buf: list[str] = []
        self._tui_start = datetime.now()
        self._session_start_stats = core.load_stats()
        self._compacting: bool = False
        self._last_user_msg_at: datetime = datetime.now()
        self._turn_active: bool = False
        self._wandering_active: bool = False
        self._wandering_thread: threading.Thread | None = None
        self._wandering_count: int = 0
        self._next_wandering_at: datetime | None = self._compute_next_wandering()

    def _compute_next_wandering(self) -> "datetime | None":
        from datetime import timedelta
        fires = core._WANDERING_FIRE_AT_MINUTES
        if self._wandering_count >= len(fires):
            return None
        return self._last_user_msg_at + timedelta(minutes=fires[self._wandering_count])

    def compose(self) -> ComposeResult:
        with Horizontal():
            with Vertical(id="sidebar"):
                yield ListView(
                    *[ListItem(Label(name), id=f"item-{name}") for name, _ in SIDEBAR_ITEMS],
                    id="sidebar-list",
                )
            with Vertical(id="content"):
                self._views: dict[str, Vertical] = {}
                for name, _ in SIDEBAR_ITEMS:
                    if name == "chat":
                        view = ChatView(id="view-chat")
                    elif name == "memory":
                        view = MemoryView(id="view-memory")
                    elif name == "journal":
                        view = JournalView(id="view-journal")
                    elif name == "requests":
                        view = RequestsView(id="view-requests")
                    elif name == "skills":
                        view = SkillsView(id="view-skills")
                    elif name == "tools":
                        view = ToolsView(id="view-tools")
                    elif name == "dashboard":
                        view = DashboardView(id="view-dashboard")
                    elif name == "agent":
                        view = AgentView(id="view-agent")
                    else:
                        view = PlaceholderView(name)
                        view.id = f"view-{name}"
                    self._views[name] = view
                    yield view

    def on_mount(self) -> None:
        self.push_screen(WelcomeScreen())
        first_run = not core.is_configured()
        initial = "dashboard" if first_run else "chat"
        self._show_only(initial)
        sl = self.query_one("#sidebar-list", ListView)
        threading.Thread(target=self._wandering_watcher, daemon=True).start()
        sl.index = next(i for i, (name, _) in enumerate(SIDEBAR_ITEMS) if name == initial)
        self._set_agent_tab("")

    def _refresh_identity(self) -> None:
        chat = self._views.get("chat")
        if chat is not None:
            try:
                log = chat.query_one("#chat-log", ChatLog)
                chat._mount_visible(log, scroll_to_end=True)
            except Exception:
                pass
        self._set_agent_tab("")

    def _show_only(self, name: str) -> None:
        self.current_tab = name
        if name == "chat":
            self._set_agent_tab("")
        for n, view in self._views.items():
            view.display = n == name
        active = self._views.get(name)
        refresh = getattr(active, "refresh_data", None)
        if callable(refresh):
            try:
                refresh()
            except Exception:
                pass

    def action_select_tab(self, index: int) -> None:
        if 0 <= index < len(SIDEBAR_ITEMS):
            name = SIDEBAR_ITEMS[index][0]
            self._show_only(name)
            sl = self.query_one("#sidebar-list", ListView)
            sl.index = index

    def action_interrupt(self) -> None:
        if self._turn_active or self._wandering_active:
            core._INTERRUPT.set()
            self._views["chat"].post_dim("stopping…")

    def _agent_tab_base(self) -> str:
        name = core.AGENT_NAME if core.is_configured() else "agent"
        name = (name or "agent").strip().lower()[:12]
        return name or "agent"

    def _set_agent_tab(self, suffix: str = "") -> None:
        try:
            self.query_one("#item-agent", ListItem).query_one(Label).update(f"{self._agent_tab_base()}{suffix}")
        except Exception:
            pass

    def _finish_agent_tab(self) -> None:
        self._set_agent_tab("" if self.current_tab == "chat" else "!")

    @on(ListView.Highlighted, "#sidebar-list")
    def on_sidebar_highlight(self, event: ListView.Highlighted) -> None:
        if event.item is None:
            return
        idx = self.query_one("#sidebar-list", ListView).index
        if idx is None:
            return
        name = SIDEBAR_ITEMS[idx][0]
        self._show_only(name)

    @on(ChatInput.Submitted)
    def on_chat_submit(self, event: ChatInput.Submitted) -> None:
        text = event.value
        if not text:
            return
        self._send_user_message(text)

    def _send_user_message(self, text: str) -> None:
        text = text.strip()
        self._last_user_msg_at = datetime.now()
        self._wandering_count = 0
        self._next_wandering_at = self._compute_next_wandering()
        if text.startswith("/"):
            self._handle_slash(text)
            return
        chat_view = self._views["chat"]
        if self._compacting:
            chat_view.post_dim("hold on, still compacting context…")
            return
        if self._turn_active:
            chat_view.post_dim("still working on the last message…")
            return
        self._turn_active = True
        self._set_agent_tab("…")
        chat_view.post_message_now("user", text)
        agent_view = self._views.get("agent")
        if agent_view is not None:
            agent_view.transition("thinking")
        if self._wandering_active:
            core._INTERRUPT.set()
            chat_view.post_dim("interrupting wandering, drain in progress…")
            threading.Thread(
                target=self._drain_wandering_then_dispatch,
                args=(text,),
                daemon=True,
            ).start()
        else:
            self.run_worker(self._drive_turn(text), exclusive=True, thread=True)

    def _drain_wandering_then_dispatch(self, text: str) -> None:
        t = self._wandering_thread
        if t is not None and t.is_alive():
            t.join(timeout=90.0)
            if t.is_alive():
                self.call_from_thread(
                    self._views["chat"].post_dim,
                    "wandering didn't exit in 90s; message dropped, send it again",
                )
                self.call_from_thread(self._release_turn)
                return
        core._INTERRUPT.clear()
        self.call_from_thread(self._dispatch_turn_worker, text)

    def _release_turn(self) -> None:
        self._turn_active = False
        self._set_agent_tab("")
        agent_view = self._views.get("agent")
        if agent_view is not None:
            if self._wandering_active:
                agent_view.set_state("wandering")
            else:
                agent_view.set_idle()

    def _dispatch_turn_worker(self, text: str) -> None:
        if self._compacting:
            self._views["chat"].post_dim(
                "compaction started during the drain; message dropped, send it again"
            )
            self._release_turn()
            return
        self.run_worker(self._drive_turn(text), exclusive=True, thread=True)

    def _drain_wandering_then_call(self, label: str, fn, *args) -> None:
        t = self._wandering_thread
        if t is not None and t.is_alive():
            t.join(timeout=90.0)
            if t.is_alive():
                self.call_from_thread(
                    self._views["chat"].post_dim,
                    f"{label}: wandering didn't exit in 90s, aborting",
                )
                return
        core._INTERRUPT.clear()
        self.call_from_thread(self._recheck_then_call, label, fn, *args)

    def _recheck_then_call(self, label: str, fn, *args) -> None:
        if self._turn_active or self._compacting or self._wandering_active:
            self._views["chat"].post_dim(
                f"{label}: something else started during the drain; aborted, try again"
            )
            return
        fn(*args)


    def _handle_slash(self, text: str) -> None:
        chat_view = self._views["chat"]
        cmd = text.split(maxsplit=1)[0].lower()
        if cmd == "/new":
            parts = text.split(maxsplit=1)
            self._cmd_new(parts[1].strip() if len(parts) > 1 else "")
        elif cmd == "/clear":
            self._cmd_new()
        elif cmd == "/sessions":
            self._cmd_sessions()
        elif cmd == "/resume":
            self._cmd_resume(text)
        elif cmd == "/name":
            self._cmd_name(text)
        elif cmd == "/help":
            self._cmd_help()
        elif cmd == "/last":
            self._cmd_last()
        elif cmd == "/zen":
            self._cmd_zen()
        elif cmd == "/thinking":
            self._cmd_thinking(text)
        elif cmd == "/rewind":
            self._cmd_rewind(text)
        elif cmd == "/compact":
            self._cmd_compact()
        elif cmd == "/template":
            self._cmd_template(text)
        elif cmd == "/bible":
            self._cmd_bible(text)
        elif cmd == "/wandering":
            self._cmd_wandering(text)
        else:
            chat_view.post_dim(f"unknown command: {cmd} (try /help)")

    def _cmd_new(self, name: str = "") -> None:
        chat_view = self._views["chat"]
        if self._compacting:
            chat_view.post_dim("/new: compacting context, try again in a moment")
            return
        if self._turn_active:
            chat_view.post_dim("/new: a turn is running, try again in a moment")
            return
        if self._wandering_active:
            core._INTERRUPT.set()
            chat_view.post_dim("/new: draining wandering first…")
            threading.Thread(
                target=self._drain_wandering_then_call,
                args=("/new", self._do_new, name),
                daemon=True,
            ).start()
            return
        self._do_new(name)

    def _do_new(self, name: str = "") -> None:
        chat_view = self._views["chat"]
        core.save_messages(self.messages)
        core.create_session(name)
        self.messages = [{"role": "system", "content": core.SYSTEM_PROMPT}]
        if core.BIBLE_MODE:
            try:
                core.regenerate_bible()
                self.messages.append(core.bible_load_instruction())
            except Exception:
                pass
        self._session_start_stats = core.load_stats()
        chat_view._all_entries = []
        log = chat_view.query_one("#chat-log", ChatLog)
        log.remove_children()
        chat_view._last_date = None
        chat_view._refresh_hint()
        label = f' "{name}"' if name else ""
        chat_view.post_dim(f"new session{label} · previous kept (/sessions to resume)")

    def _cmd_name(self, text: str) -> None:
        chat_view = self._views["chat"]
        parts = text.split(maxsplit=1)
        name = parts[1].strip() if len(parts) > 1 else ""
        if not name:
            chat_view.post_dim("usage: /name <text>")
            return
        sid = core.current_session_id()
        if sid and core.rename_session(sid, name):
            chat_view.post_dim(f'session named "{name}"')
        else:
            chat_view.post_dim("couldn't rename session")

    def _cmd_sessions(self) -> None:
        chat_view = self._views["chat"]
        sessions = core.list_sessions()
        cur = core.current_session_id()
        self._session_order = [s["id"] for s in sessions]
        if not sessions:
            chat_view.post_dim("no sessions yet")
            return
        lines = []
        for i, s in enumerate(sessions, 1):
            mark = "*" if s["id"] == cur else " "
            name = s.get("name") or "untitled"
            prev = s.get("preview") or ""
            lines.append(
                f'{mark}{i:>2}. {name}  ·  {s.get("updated", "")}  ·  '
                f'{s.get("msg_count", 0)} msgs  ·  {prev}'
            )
        lines.append("")
        lines.append("/resume <n> to switch  ·  * = current")
        chat_view.post_dim("\n".join(lines))

    def _cmd_resume(self, text: str) -> None:
        chat_view = self._views["chat"]
        parts = text.split(maxsplit=1)
        arg = parts[1].strip() if len(parts) > 1 else ""
        if not arg.isdigit():
            chat_view.post_dim("usage: /resume <n>  (see /sessions)")
            return
        order = getattr(self, "_session_order", None)
        if not order:
            order = [s["id"] for s in core.list_sessions()]
            self._session_order = order
        n = int(arg)
        if n < 1 or n > len(order):
            chat_view.post_dim(f"no session {n} (see /sessions)")
            return
        sid = order[n - 1]
        if sid == core.current_session_id():
            chat_view.post_dim("already on that session")
            return
        if self._compacting:
            chat_view.post_dim("/resume: compacting context, try again in a moment")
            return
        if self._turn_active:
            chat_view.post_dim("/resume: a turn is running, try again in a moment")
            return
        if self._wandering_active:
            core._INTERRUPT.set()
            chat_view.post_dim("/resume: draining wandering first…")
            threading.Thread(
                target=self._drain_wandering_then_call,
                args=("/resume", self._do_resume, sid),
                daemon=True,
            ).start()
            return
        self._do_resume(sid)

    def _do_resume(self, sid: str) -> None:
        chat_view = self._views["chat"]
        core.save_messages(self.messages)
        if not core.switch_session(sid):
            chat_view.post_dim("switch failed")
            return
        saved = core.load_messages()
        self.messages = saved if saved else [{"role": "system", "content": core.SYSTEM_PROMPT}]
        self._session_start_stats = core.load_stats()
        chat_view._all_entries = list(_parse_chat_entries(core.load_chat_text()))
        log = chat_view.query_one("#chat-log", ChatLog)
        chat_view._last_date = None
        chat_view._mount_visible(log, scroll_to_end=True)
        chat_view._refresh_hint()
        name = core.read_session_meta(sid).get("name") or "untitled"
        chat_view.post_dim(f"resumed: {name}")

    def _cmd_help(self) -> None:
        chat_view = self._views["chat"]
        thinking = "on" if core.THINKING_ENABLED else "off"
        active_model = core.MODEL
        prefix = "on" if core.USER_PREFIX_ENABLED else "off"
        bible = "on" if core.BIBLE_MODE else "off"
        wandering = "on" if core.WANDERING_ENABLED else "off"
        chat_view.post_dim(
            f"/bible [on|off|toggle]     slim prompt + bible.md vs full inline (current: {bible})\n"
            "/new [name]                start a fresh session (previous kept)\n"
            "/clear                     alias of /new\n"
            "/sessions                  list saved sessions\n"
            "/resume <n>                switch to session n (see /sessions)\n"
            "/name <text>               name the current session\n"
            "/compact                   compact context now (auto-runs at threshold)\n"
            "/help                      show this list\n"
            "/last                      scroll to last agent message\n"
            f"/template [on|off|toggle]  user-message prefix (current: {prefix}) · model: {active_model}\n"
            f"/wandering [on|off|toggle] autonomous idle activity (current: {wandering})\n"
            "/zen                       toggle minimalist view\n"
            "/rewind [n]                drop last n user turns (default 1)\n"
            f"/thinking [on|off|toggle]  current: {thinking}"
        )

    def _cmd_wandering(self, text: str) -> None:
        chat_view = self._views["chat"]
        parts = text.split(maxsplit=1)
        arg = parts[1].strip().lower() if len(parts) > 1 else "toggle"
        if arg in ("on", "enable", "true", "1"):
            core.WANDERING_ENABLED = True
        elif arg in ("off", "disable", "false", "0"):
            core.WANDERING_ENABLED = False
        elif arg in ("toggle", "flip", ""):
            core.WANDERING_ENABLED = not core.WANDERING_ENABLED
        elif arg in ("status", "show", "?"):
            pass
        else:
            chat_view.post_dim(f"/wandering: unknown arg '{arg}' (use on/off/toggle)")
            return
        state = "on" if core.WANDERING_ENABLED else "off"
        detail = (
            "the agent acts on its own after idle stretches"
            if core.WANDERING_ENABLED
            else "no new autonomous sessions; an in-flight one finishes, a user message still ends it"
        )
        chat_view.post_dim(f"/wandering: {state} — {detail}")

    def _cmd_bible(self, text: str) -> None:
        chat_view = self._views["chat"]
        parts = text.split(maxsplit=1)
        arg = parts[1].strip().lower() if len(parts) > 1 else "toggle"
        if arg in ("on", "enable", "true", "1"):
            core.BIBLE_MODE = True
        elif arg in ("off", "disable", "false", "0"):
            core.BIBLE_MODE = False
        elif arg in ("toggle", "flip", ""):
            core.BIBLE_MODE = not core.BIBLE_MODE
        elif arg in ("status", "show", "?"):
            pass
        else:
            chat_view.post_dim(f"/bible: unknown arg '{arg}' (use on/off/toggle)")
            return
        core.SYSTEM_PROMPT = core.load_system_prompt()
        state = "on" if core.BIBLE_MODE else "off"
        detail = (
            "slim system prompt; memory/skills/requests live in bible.md (read on fresh context)"
            if core.BIBLE_MODE
            else "full system prompt; memory/skills/requests inline, seen every turn"
        )
        chat_view.post_dim(
            f"/bible: {state} — {detail}. takes effect on next /clear or restart "
            "(current session keeps its existing system prompt)."
        )

    def _cmd_template(self, text: str) -> None:
        chat_view = self._views["chat"]
        parts = text.split(maxsplit=1)
        arg = parts[1].strip().lower() if len(parts) > 1 else "toggle"
        if arg in ("on", "enable", "true", "1"):
            core.USER_PREFIX_ENABLED = True
        elif arg in ("off", "disable", "false", "0"):
            core.USER_PREFIX_ENABLED = False
        elif arg in ("toggle", "flip", ""):
            core.USER_PREFIX_ENABLED = not core.USER_PREFIX_ENABLED
        elif arg in ("status", "show", "?"):
            pass
        else:
            chat_view.post_dim(f"/template: unknown arg '{arg}' (use on/off/toggle)")
            return
        state = "on" if core.USER_PREFIX_ENABLED else "off"
        detail = (
            "user messages sent as [HH:MM user] <text>"
            if core.USER_PREFIX_ENABLED
            else "user messages sent verbatim (clean); identity/time from system prompt + date tool"
        )
        chat_view.post_dim(f"/template: prefix {state} — {detail}")

    def _cmd_compact(self) -> None:
        chat_view = self._views["chat"]
        if self._compacting:
            chat_view.post_dim("/compact: already compacting")
            return
        if self._turn_active:
            chat_view.post_dim("/compact: a turn is running, try again in a moment")
            return
        if self._wandering_active:
            core._INTERRUPT.set()
            chat_view.post_dim("/compact: draining wandering first…")
            threading.Thread(
                target=self._drain_wandering_then_call,
                args=("/compact", self._start_compaction),
                daemon=True,
            ).start()
            return
        self._start_compaction()

    def _cmd_rewind(self, text: str) -> None:
        chat_view = self._views["chat"]
        if self._compacting:
            chat_view.post_dim("/rewind: not while compacting context, try again in a moment")
            return
        if self._turn_active:
            chat_view.post_dim("/rewind: a turn is running, try again in a moment")
            return
        if self._wandering_active:
            core._INTERRUPT.set()
            chat_view.post_dim("/rewind: draining wandering first…")
            threading.Thread(
                target=self._drain_wandering_then_call,
                args=("/rewind", self._do_rewind, text),
                daemon=True,
            ).start()
            return
        self._do_rewind(text)

    def _do_rewind(self, text: str) -> None:
        chat_view = self._views["chat"]
        parts = text.split(maxsplit=1)
        if len(parts) > 1:
            try:
                n = int(parts[1].strip())
            except ValueError:
                chat_view.post_dim(f"/rewind: not a number: {parts[1]!r}")
                return
        else:
            n = 1
        if n < 1:
            chat_view.post_dim("/rewind: n must be >= 1")
            return

        user_indices = [
            i for i, m in enumerate(self.messages)
            if m.get("role") == "user"
            and not (m.get("content") or "").startswith("(continue")
        ]
        if not user_indices:
            chat_view.post_dim("/rewind: no user turns to remove")
            return
        n = min(n, len(user_indices))
        cutoff = user_indices[-n]
        self.messages = self.messages[:cutoff]
        core.save_messages(self.messages)

        import re as _re
        chat_text = core.load_chat_text()
        user_hdr = _re.compile(r"^\[\d{4}-\d{2}-\d{2} \d{2}:\d{2} user\]", _re.MULTILINE)
        matches = list(user_hdr.finditer(chat_text))
        if len(matches) >= n:
            new_chat = chat_text[:matches[-n].start()]
        elif matches:
            new_chat = chat_text[:matches[0].start()]
        else:
            new_chat = chat_text
        try:
            core.CHAT_PATH.write_text(new_chat, encoding="utf-8")
        except OSError as e:
            chat_view.post_dim(f"/rewind: chat.md write failed: {e}")
            return

        chat_view._all_entries = list(_parse_chat_entries(new_chat))
        log = chat_view.query_one("#chat-log", ChatLog)
        chat_view._mount_visible(log, scroll_to_end=True)

        chat_view.post_dim(f"r({n})")

    def _cmd_thinking(self, text: str) -> None:
        chat_view = self._views["chat"]
        parts = text.split(maxsplit=1)
        arg = parts[1].strip().lower() if len(parts) > 1 else "toggle"
        if arg in ("on", "enable", "true", "1"):
            core.THINKING_ENABLED = True
        elif arg in ("off", "disable", "false", "0"):
            core.THINKING_ENABLED = False
        elif arg in ("toggle", "flip", ""):
            core.THINKING_ENABLED = not core.THINKING_ENABLED
        elif arg in ("status", "show", "?"):
            pass
        else:
            chat_view.post_dim(f"/thinking: unknown arg '{arg}' (use on/off/toggle)")
            return
        state = "on" if core.THINKING_ENABLED else "off"
        chat_view.post_dim(f"thinking: {state}")

    def _cmd_zen(self) -> None:
        chat_view = self._views["chat"]
        chat_view._zen_mode = not chat_view._zen_mode
        state = "on" if chat_view._zen_mode else "off"
        log = chat_view.query_one("#chat-log", ChatLog)
        chat_view._mount_visible(log, scroll_to_end=True)
        chat_view.post_dim(f"zen mode: {state}")

    def _cmd_last(self) -> None:
        chat_view = self._views["chat"]
        log = chat_view.query_one("#chat-log", ChatLog)
        last_agent_msg = None
        for child in reversed(list(log.children)):
            if isinstance(child, ChatMessage):
                last_agent_msg = child
                break
        if last_agent_msg is None:
            chat_view.post_dim("no agent message in current view (bump ← →)")
            return
        log.scroll_to_widget(last_agent_msg, top=True, animate=False)


    def _start_compaction(self) -> None:
        if self._compacting:
            return
        self._compacting = True
        chat_view = self._views["chat"]
        chat_view.post_dim("compacting context…")
        snapshot = [dict(m) for m in self.messages]
        threading.Thread(
            target=self._compaction_worker, args=(snapshot,), daemon=True
        ).start()

    def _compaction_worker(self, snapshot: list[dict]) -> None:
        try:
            new_messages, info = core.compact_messages(snapshot)
        except Exception as e:
            self.call_from_thread(self._compaction_failed, f"{type(e).__name__}: {e}")
            return
        self.call_from_thread(self._compaction_done, new_messages, info)

    def _compaction_done(self, new_messages: list[dict], info: dict) -> None:
        chat_view = self._views["chat"]
        if info.get("compacted"):
            self.messages = new_messages
            if core.BIBLE_MODE:
                try:
                    core.regenerate_bible()
                    self.messages.append(core.bible_load_instruction())
                except Exception:
                    pass
            core.save_messages(self.messages)
            core.record_compaction(info)
            chat_view.post_dim(
                f"compacted {info['compacted_count']} messages → summary "
                f"({info['old_count']} → {info['new_count']})"
            )
        else:
            chat_view.post_dim(f"no compaction: {info.get('reason', 'unknown')}")
        self._compacting = False

    def _compaction_failed(self, err: str) -> None:
        chat_view = self._views["chat"]
        chat_view.post_dim(f"compaction failed: {err}")
        self._compacting = False


    def _wandering_watcher(self) -> None:
        import time as _time
        while True:
            _time.sleep(10)
            try:
                if not core.WANDERING_ENABLED:
                    continue
                if self._turn_active or self._wandering_active or self._compacting:
                    continue
                if self._next_wandering_at is None:
                    continue
                if datetime.now() < self._next_wandering_at:
                    continue
                self.call_from_thread(self._start_wandering)
            except Exception:
                continue

    def _start_wandering(self) -> None:
        if self._wandering_active or self._turn_active or self._compacting:
            return
        from datetime import timedelta
        idle_min = int((datetime.now() - self._last_user_msg_at).total_seconds() // 60)
        self._wandering_active = True
        self._wandering_thread = threading.Thread(
            target=self._wandering_worker, args=(self.messages, idle_min), daemon=True
        )
        self._wandering_thread.start()

    def _wandering_worker(self, messages: list, idle_min: int) -> None:
        chat_view = self._views["chat"]
        agent_view = self._views.get("agent")
        last_metrics: dict = {}

        def on_assistant_done(content):
            if not content:
                return
            self.call_from_thread(chat_view.post_message_now, "asst", content)
            if agent_view is not None:
                self.call_from_thread(agent_view.transition, "wandering")

        def on_reasoning_done(text):
            self.call_from_thread(chat_view.post_reasoning_now, text)

        def on_tool_call(name, args):
            args_json = json.dumps(args)
            self.call_from_thread(chat_view.post_message_now, "tool", f"{name}: {args_json}")
            if agent_view is not None:
                self.call_from_thread(agent_view.transition, _tool_action_text(name, args))

        def on_tool_result(name, preview, serialized):
            ellipsis = "…" if len(serialized) > 200 else ""
            self.call_from_thread(chat_view.post_message_now, "←", f"{preview}{ellipsis}")
            if agent_view is not None:
                self.call_from_thread(agent_view.transition, "thinking")

        def on_metrics(p):
            last_metrics.clear()
            last_metrics.update(p)

        def on_reflection_started():
            self.call_from_thread(chat_view.post_dim, "· reflection started")

        def on_reflection_done(summary):
            self.call_from_thread(chat_view.post_dim, f"· reflection done: {summary}")

        def on_wandering_started():
            if agent_view is not None:
                self.call_from_thread(agent_view.transition, "wandering")

        def on_wandering_ended():
            if agent_view is not None:
                self.call_from_thread(agent_view.set_idle)

        def on_wandering_error(msg):
            self.call_from_thread(chat_view.post_dim, f"· wandering: {msg}")

        callbacks = {
            "on_assistant_done": on_assistant_done,
            "on_reasoning_done": on_reasoning_done,
            "on_tool_call": on_tool_call,
            "on_tool_result": on_tool_result,
            "on_metrics": on_metrics,
            "on_reflection_started": on_reflection_started,
            "on_reflection_done": on_reflection_done,
            "on_wandering_started": on_wandering_started,
            "on_wandering_ended": on_wandering_ended,
            "on_wandering_error": on_wandering_error,
        }
        try:
            self._tool_iters_since_reflection = core.run_wandering_turn(
                messages, callbacks, idle_minutes=idle_min,
                tool_iters_carry=self._tool_iters_since_reflection,
            )
        except Exception as e:
            self.call_from_thread(chat_view.post_dim, f"wandering crash: {type(e).__name__}: {e}")
        finally:
            self._wandering_active = False
            self._wandering_count += 1
            self._next_wandering_at = self._compute_next_wandering()
            if agent_view is not None:
                self.call_from_thread(agent_view.set_idle)
            if last_metrics and core.should_compact(last_metrics.get("pt", 0)) and not self._compacting:
                self.call_from_thread(self._start_compaction)

    async def _drive_turn(self, text: str) -> None:
        self._turn_active = True
        try:
            chat_view = self._views["chat"]

            last_metrics: dict = {}
            agent_view = self._views.get("agent")

            def on_assistant_done(content):
                if not content:
                    return
                self.call_from_thread(chat_view.post_message_now, "asst", content)
                if agent_view is not None:
                    self.call_from_thread(agent_view.transition, "chatting")

            def on_reasoning_done(text):
                self.call_from_thread(chat_view.post_reasoning_now, text)

            def on_tool_call(name, args):
                args_json = json.dumps(args)
                self.call_from_thread(chat_view.post_message_now, "tool", f"{name}: {args_json}")
                if agent_view is not None:
                    self.call_from_thread(agent_view.transition, _tool_action_text(name, args))

            def on_tool_result(name, preview, serialized):
                ellipsis = "…" if len(serialized) > 200 else ""
                self.call_from_thread(chat_view.post_message_now, "←", f"{preview}{ellipsis}")
                if agent_view is not None:
                    self.call_from_thread(agent_view.transition, "thinking")

            def on_metrics(p):
                last_metrics.clear()
                last_metrics.update(p)

            def on_reflection_started():
                self.call_from_thread(chat_view.post_dim, "· reflection started")

            def on_reflection_done(summary):
                self.call_from_thread(chat_view.post_dim, f"· reflection done: {summary}")

            callbacks = {
                "on_assistant_done": on_assistant_done,
                "on_reasoning_done": on_reasoning_done,
                "on_tool_call": on_tool_call,
                "on_tool_result": on_tool_result,
                "on_metrics": on_metrics,
                "on_reflection_started": on_reflection_started,
                "on_reflection_done": on_reflection_done,
            }
            try:
                self._tool_iters_since_reflection = core.run_turn(
                    self.messages,
                    text,
                    callbacks,
                    tool_iters_carry=self._tool_iters_since_reflection,
                )
            except Exception as e:
                self.call_from_thread(chat_view.post_dim, f"error: {type(e).__name__}: {e}")
                if agent_view is not None:
                    self.call_from_thread(agent_view.set_idle)
                return

            if agent_view is not None:
                self.call_from_thread(agent_view.set_idle)

            if last_metrics:
                self.call_from_thread(
                    chat_view.set_metric,
                    f"{last_metrics['pt']}t · {last_metrics['g_speed']:.1f} t/s · {last_metrics['ttft']:.2f}s",
                )
                if core.should_compact(last_metrics.get("pt", 0)) and not self._compacting:
                    self.call_from_thread(self._start_compaction)
        finally:
            self._turn_active = False
            try:
                self.call_from_thread(self._finish_agent_tab)
            except Exception:
                pass


def main() -> None:
    app = AgentApp()
    app.run()


if __name__ == "__main__":
    main()
