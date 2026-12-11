"""Pure-Python VT100/ANSI 2D terminal screen buffer with scroll regions, cell_len, and mouse tracking."""

from __future__ import annotations

from dataclasses import dataclass

from rich.cells import cell_len
from rich.color import Color
from rich.style import Style
from rich.text import Text

_ANSI_16 = (
    "#000000", "#cd3131", "#0dbc79", "#e5e510", "#2472c8", "#bc3fbc", "#11a8cd", "#e5e5e5",
    "#666666", "#f14c4c", "#23d18b", "#f5f543", "#3b8eea", "#d670d6", "#29b8db", "#ffffff",
)


def _color_256(idx: int) -> str:
    if 0 <= idx < 16:
        return _ANSI_16[idx]
    if 16 <= idx < 232:
        n = idx - 16
        levels = (0, 95, 135, 175, 215, 255)
        r = levels[n // 36]
        g = levels[(n % 36) // 6]
        b = levels[n % 6]
        return f"#{r:02x}{g:02x}{b:02x}"
    if 232 <= idx <= 255:
        v = 8 + (idx - 232) * 10
        return f"#{v:02x}{v:02x}{v:02x}"
    return "#ffffff"


@dataclass(slots=True)
class _Cell:
    ch: str = " "
    fg: str | None = None
    bg: str | None = None
    bold: bool = False
    dim: bool = False
    italic: bool = False
    underline: bool = False
    reverse: bool = False
    is_continuation: bool = False

    def style(self) -> Style:
        fg = self.fg
        bg = self.bg
        if self.reverse:
            fg, bg = (bg or "#0c0c0d"), (fg or "#e8eaed")
        return Style(
            color=Color.parse(fg) if fg else None,
            bgcolor=Color.parse(bg) if bg else None,
            bold=self.bold,
            dim=self.dim,
            italic=self.italic,
            underline=self.underline,
        )


class VTScreenBuffer:
    """Maintains primary & alternate VT100 screens with DECSTBM scroll regions and SGR."""

    def __init__(self, cols: int = 100, rows: int = 28) -> None:
        self.cols = max(20, cols)
        self.rows = max(8, rows)
        self._primary = self._make_grid(self.cols, self.rows)
        self._alt = self._make_grid(self.cols, self.rows)
        self.is_alt_screen = False
        self.uses_cursor_addressing = False
        self.mouse_tracking = False
        self.mouse_any_event = False
        self.mouse_sgr = False
        self.cx = 0
        self.cy = 0
        self._saved_cx = 0
        self._saved_cy = 0
        self._scroll_top = 0
        self._scroll_bottom = self.rows - 1

        # Active SGR state
        self._fg: str | None = None
        self._bg: str | None = None
        self._bold = False
        self._dim = False
        self._italic = False
        self._underline = False
        self._reverse = False
        self._pending_wrap = False

        # Incremental VT parser state
        self._state = "normal"  # "normal" | "esc" | "csi" | "osc" | "osc_esc" | "charset"
        self._csi_buf = ""

    @staticmethod
    def _make_grid(cols: int, rows: int) -> list[list[_Cell]]:
        return [[_Cell() for _ in range(cols)] for _ in range(rows)]

    @property
    def _grid(self) -> list[list[_Cell]]:
        return self._alt if self.is_alt_screen else self._primary

    def resize(self, cols: int, rows: int) -> None:
        cols = max(20, cols)
        rows = max(8, rows)
        if cols == self.cols and rows == self.rows:
            return
        for attr in ("_primary", "_alt"):
            old = getattr(self, attr)
            new = self._make_grid(cols, rows)
            for y in range(min(rows, len(old))):
                for x in range(min(cols, len(old[y]))):
                    c = old[y][x]
                    if c.is_continuation and x == 0:
                        c = _Cell()
                    new[y][x] = c
                # Prevent dangling half-wide char on the right edge
                if cols > 0 and cell_len(new[y][cols - 1].ch) == 2:
                    new[y][cols - 1] = _Cell()
            setattr(self, attr, new)
        self.cols = cols
        self.rows = rows
        self._scroll_top = 0
        self._scroll_bottom = rows - 1
        self.cx = min(self.cx, cols - 1)
        self.cy = min(self.cy, rows - 1)
        self._pending_wrap = False

    def feed(self, text: str) -> None:
        """Process decoded VT/ANSI characters into the screen buffer."""
        for ch in text:
            if self._state == "normal":
                if ch == "\x1b":
                    self._state = "esc"
                elif ch == "\r":
                    self.cx = 0
                    self._pending_wrap = False
                elif ch == "\n":
                    self._pending_wrap = False
                    self._linefeed()
                elif ch == "\b":
                    self._pending_wrap = False
                    if self.cx > 0:
                        self.cx -= 1
                elif ch == "\t":
                    self._pending_wrap = False
                    nxt = ((self.cx // 8) + 1) * 8
                    self.cx = min(self.cols - 1, nxt)
                elif ord(ch) >= 32:
                    self._put_char(ch)
            elif self._state == "esc":
                if ch == "[":
                    self._state = "csi"
                    self._csi_buf = ""
                elif ch == "]":
                    self._state = "osc"
                elif ch == "D":
                    self._linefeed()
                    self._state = "normal"
                elif ch == "E":
                    self.cx = 0
                    self._linefeed()
                    self._state = "normal"
                elif ch == "M":
                    self._reverse_index()
                    self._state = "normal"
                elif ch == "7":
                    self._saved_cx, self._saved_cy = self.cx, self.cy
                    self._state = "normal"
                elif ch == "8":
                    self.cx, self.cy = self._saved_cx, self._saved_cy
                    self._state = "normal"
                elif ch == "c":
                    self._clear_grid(self._grid)
                    self.cx = 0
                    self.cy = 0
                    self._scroll_top = 0
                    self._scroll_bottom = self.rows - 1
                    self._state = "normal"
                elif ch in ("(", ")", "*", "+"):
                    self._state = "charset"
                else:
                    self._state = "normal"
            elif self._state == "charset":
                self._state = "normal"
            elif self._state == "osc":
                if ch == "\x07":
                    self._state = "normal"
                elif ch == "\x1b":
                    self._state = "osc_esc"
            elif self._state == "osc_esc":
                if ch == "\\":
                    self._state = "normal"
                else:
                    self._state = "osc"
            elif self._state == "csi":
                if "@" <= ch <= "~":
                    self._dispatch_csi(self._csi_buf, ch)
                    self._state = "normal"
                else:
                    self._csi_buf += ch

    def _put_char(self, ch: str) -> None:
        w = cell_len(ch)
        if w <= 0:
            return

        # In alt-screen TUIs (concord, weathr, ai-agent), clamp at right edge instead of wrapping
        # so an in-flight wider frame during resize never shifts subsequent rows diagonally.
        if self._pending_wrap:
            if self.is_alt_screen:
                return
            self._pending_wrap = False
            self.cx = 0
            self._linefeed()

        if w == 2:
            if self.cx >= self.cols - 1:
                if self.is_alt_screen:
                    return
                self.cx = 0
                self._linefeed()
            row = self._grid[self.cy]
            row[self.cx] = _Cell(
                ch=ch,
                fg=self._fg,
                bg=self._bg,
                bold=self._bold,
                dim=self._dim,
                italic=self._italic,
                underline=self._underline,
                reverse=self._reverse,
            )
            row[self.cx + 1] = _Cell(ch="", is_continuation=True)
            if self.cx + 2 >= self.cols:
                self.cx = self.cols - 1
                self._pending_wrap = True
            else:
                self.cx += 2
            return

        row = self._grid[self.cy]
        if row[self.cx].is_continuation and self.cx > 0:
            row[self.cx - 1] = _Cell()
        if self.cx + 1 < self.cols and row[self.cx + 1].is_continuation:
            row[self.cx + 1] = _Cell()
        row[self.cx] = _Cell(
            ch=ch,
            fg=self._fg,
            bg=self._bg,
            bold=self._bold,
            dim=self._dim,
            italic=self._italic,
            underline=self._underline,
            reverse=self._reverse,
        )
        if self.cx + 1 >= self.cols:
            self._pending_wrap = True
        else:
            self.cx += 1

    def _scroll_up(self, top: int, bottom: int, count: int = 1) -> None:
        grid = self._grid
        count = min(count, bottom - top + 1)
        for _ in range(count):
            del grid[top]
            grid.insert(bottom, [_Cell() for _ in range(self.cols)])

    def _scroll_down(self, top: int, bottom: int, count: int = 1) -> None:
        grid = self._grid
        count = min(count, bottom - top + 1)
        for _ in range(count):
            del grid[bottom]
            grid.insert(top, [_Cell() for _ in range(self.cols)])

    def _linefeed(self) -> None:
        if self.cy == self._scroll_bottom:
            self._scroll_up(self._scroll_top, self._scroll_bottom, 1)
        elif self.cy < self.rows - 1:
            self.cy += 1

    def _reverse_index(self) -> None:
        if self.cy == self._scroll_top:
            self._scroll_down(self._scroll_top, self._scroll_bottom, 1)
        elif self.cy > 0:
            self.cy -= 1

    def _clear_grid(self, grid: list[list[_Cell]]) -> None:
        for y in range(self.rows):
            for x in range(self.cols):
                grid[y][x] = _Cell()

    def _dispatch_csi(self, raw_params: str, cmd: str) -> None:
        private = raw_params.startswith("?")
        clean = raw_params.lstrip("?>=!<")
        parts = [p for p in clean.split(";")] if clean else []

        def param(idx: int, default: int) -> int:
            if idx < len(parts) and parts[idx].isdigit():
                return int(parts[idx])
            return default

        if private:
            nums = {int(p) for p in parts if p.isdigit()}
            if cmd == "h":
                if nums & {1049, 1047, 47}:
                    self.is_alt_screen = True
                    self.uses_cursor_addressing = True
                    self._clear_grid(self._alt)
                    self._scroll_top = 0
                    self._scroll_bottom = self.rows - 1
                    self.cx = 0
                    self.cy = 0
                if nums & {1000, 1002, 1003}:
                    self.mouse_tracking = True
                if 1003 in nums:
                    self.mouse_any_event = True
                if 1006 in nums:
                    self.mouse_sgr = True
            elif cmd == "l":
                if nums & {1049, 1047, 47}:
                    self.is_alt_screen = False
                    self._scroll_top = 0
                    self._scroll_bottom = self.rows - 1
                if nums & {1000, 1002, 1003}:
                    self.mouse_tracking = False
                    self.mouse_any_event = False
                if 1006 in nums:
                    self.mouse_sgr = False
            return

        if cmd == "A":
            self._pending_wrap = False
            self.cy = max(0, self.cy - max(1, param(0, 1)))
        elif cmd == "B":
            self._pending_wrap = False
            self.cy = min(self.rows - 1, self.cy + max(1, param(0, 1)))
        elif cmd == "C":
            self._pending_wrap = False
            self.cx = min(self.cols - 1, self.cx + max(1, param(0, 1)))
        elif cmd == "D":
            self._pending_wrap = False
            self.cx = max(0, self.cx - max(1, param(0, 1)))
        elif cmd == "E":
            self._pending_wrap = False
            self.cy = min(self.rows - 1, self.cy + max(1, param(0, 1)))
            self.cx = 0
        elif cmd == "F":
            self._pending_wrap = False
            self.cy = max(0, self.cy - max(1, param(0, 1)))
            self.cx = 0
        elif cmd == "G":
            self._pending_wrap = False
            self.cx = max(0, min(self.cols - 1, param(0, 1) - 1))
        elif cmd in ("H", "f"):
            self._pending_wrap = False
            row = param(0, 1)
            col = param(1, 1)
            if row > 1 or col > 1:
                self.uses_cursor_addressing = True
            self.cy = max(0, min(self.rows - 1, row - 1))
            self.cx = max(0, min(self.cols - 1, col - 1))
        elif cmd == "d":
            self.cy = max(0, min(self.rows - 1, param(0, 1) - 1))
        elif cmd == "r":
            top = max(1, param(0, 1)) - 1
            bottom = max(1, param(1, self.rows)) - 1
            if top < bottom < self.rows:
                self._scroll_top = top
                self._scroll_bottom = bottom
            else:
                self._scroll_top = 0
                self._scroll_bottom = self.rows - 1
            self.cx = 0
            self.cy = 0
        elif cmd == "S":
            self._scroll_up(self._scroll_top, self._scroll_bottom, max(1, param(0, 1)))
        elif cmd == "T":
            self._scroll_down(self._scroll_top, self._scroll_bottom, max(1, param(0, 1)))
        elif cmd == "L":
            if self._scroll_top <= self.cy <= self._scroll_bottom:
                self._scroll_down(self.cy, self._scroll_bottom, max(1, param(0, 1)))
        elif cmd == "M":
            if self._scroll_top <= self.cy <= self._scroll_bottom:
                self._scroll_up(self.cy, self._scroll_bottom, max(1, param(0, 1)))
        elif cmd == "P":
            n = max(1, param(0, 1))
            row = self._grid[self.cy]
            del row[self.cx : self.cx + n]
            row.extend(_Cell() for _ in range(self.cols - len(row)))
        elif cmd == "@":
            n = max(1, param(0, 1))
            row = self._grid[self.cy]
            for _ in range(min(n, self.cols - self.cx)):
                row.insert(self.cx, _Cell())
            del row[self.cols :]
        elif cmd == "X":
            n = max(1, param(0, 1))
            row = self._grid[self.cy]
            for x in range(self.cx, min(self.cols, self.cx + n)):
                row[x] = _Cell()
        elif cmd == "J":
            mode = param(0, 0)
            grid = self._grid
            if mode in (2, 3):
                self._clear_grid(grid)
            elif mode == 0:
                for x in range(self.cx, self.cols):
                    grid[self.cy][x] = _Cell()
                for y in range(self.cy + 1, self.rows):
                    for x in range(self.cols):
                        grid[y][x] = _Cell()
            elif mode == 1:
                for y in range(0, self.cy):
                    for x in range(self.cols):
                        grid[y][x] = _Cell()
                for x in range(0, self.cx + 1):
                    grid[self.cy][x] = _Cell()
        elif cmd == "K":
            mode = param(0, 0)
            row = self._grid[self.cy]
            if mode == 0:
                for x in range(self.cx, self.cols):
                    row[x] = _Cell()
            elif mode == 1:
                for x in range(0, self.cx + 1):
                    row[x] = _Cell()
            elif mode == 2:
                for x in range(self.cols):
                    row[x] = _Cell()
        elif cmd == "m":
            self._apply_sgr(parts)
        elif cmd == "s":
            self._saved_cx, self._saved_cy = self.cx, self.cy
        elif cmd == "u":
            self.cx, self.cy = self._saved_cx, self._saved_cy

    def _apply_sgr(self, parts: list[str]) -> None:
        if not parts:
            parts = ["0"]
        codes = [int(p) if p.isdigit() else 0 for p in parts]
        i = 0
        while i < len(codes):
            c = codes[i]
            if c == 0:
                self._fg = None
                self._bg = None
                self._bold = False
                self._dim = False
                self._italic = False
                self._underline = False
                self._reverse = False
            elif c == 1:
                self._bold = True
            elif c == 2:
                self._dim = True
            elif c == 3:
                self._italic = True
            elif c == 4:
                self._underline = True
            elif c == 7:
                self._reverse = True
            elif c == 22:
                self._bold = False
                self._dim = False
            elif c == 23:
                self._italic = False
            elif c == 24:
                self._underline = False
            elif c == 27:
                self._reverse = False
            elif 30 <= c <= 37:
                self._fg = _ANSI_16[c - 30]
            elif c == 39:
                self._fg = None
            elif 40 <= c <= 47:
                self._bg = _ANSI_16[c - 40]
            elif c == 49:
                self._bg = None
            elif 90 <= c <= 97:
                self._fg = _ANSI_16[8 + (c - 90)]
            elif 100 <= c <= 107:
                self._bg = _ANSI_16[8 + (c - 100)]
            elif c in (38, 48):
                is_fg = c == 38
                if i + 1 < len(codes) and codes[i + 1] == 5 and i + 2 < len(codes):
                    col = _color_256(codes[i + 2])
                    if is_fg:
                        self._fg = col
                    else:
                        self._bg = col
                    i += 2
                elif i + 1 < len(codes) and codes[i + 1] == 2 and i + 4 < len(codes):
                    r, g, b = codes[i + 2], codes[i + 3], codes[i + 4]
                    col = f"#{r:02x}{g:02x}{b:02x}"
                    if is_fg:
                        self._fg = col
                    else:
                        self._bg = col
                    i += 4
            i += 1

    def render_rich_text(self) -> Text:
        """Render the current 2D grid into a non-wrapping Rich Text block."""
        grid = self._grid
        out = Text(no_wrap=True, overflow="crop")
        for y, row in enumerate(grid):
            if y > 0:
                out.append("\n")
            run_chars: list[str] = []
            run_style: Style | None = None
            for cell in row:
                if cell.is_continuation:
                    continue
                st = cell.style()
                if run_style is None:
                    run_style = st
                    run_chars.append(cell.ch)
                elif st == run_style:
                    run_chars.append(cell.ch)
                else:
                    out.append("".join(run_chars), style=run_style)
                    run_chars = [cell.ch]
                    run_style = st
            if run_chars:
                out.append("".join(run_chars), style=run_style)
        return out
