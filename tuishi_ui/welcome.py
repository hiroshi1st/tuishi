"""Minimalist animated WelcomeScreen inspired by LittleFurky's TUI agent design."""

from __future__ import annotations

from textual.app import ComposeResult
from textual.binding import Binding
from textual.screen import Screen
from textual.widgets import Static


class WelcomeScreen(Screen[None]):
    """Pure minimalist 'welcome.' splash screen with smooth fade-in and fade-out."""

    BINDINGS = [Binding("escape,enter,space,q", "skip", show=False)]

    DEFAULT_CSS = """
    WelcomeScreen {
        align: center middle;
        background: $background;
    }
    #welcome-text {
        color: $foreground 75%;
        text-align: center;
        opacity: 0%;
    }
    """

    def __init__(self) -> None:
        super().__init__()
        self._dismissed = False

    def compose(self) -> ComposeResult:
        yield Static("welcome.", id="welcome-text")

    def on_mount(self) -> None:
        text = self.query_one("#welcome-text", Static)
        text.styles.animate("opacity", value=1.0, duration=0.5)
        self.set_timer(1.5, self._fade_out)
        self.set_timer(2.0, self._finish_dismiss)

    def _fade_out(self) -> None:
        if self._dismissed:
            return
        text = self.query_one("#welcome-text", Static)
        text.styles.animate("opacity", value=0.0, duration=0.5)

    def _finish_dismiss(self) -> None:
        if not self._dismissed:
            self._dismissed = True
            self.dismiss(None)

    def action_skip(self) -> None:
        if not self._dismissed:
            self._dismissed = True
            self.dismiss(None)
