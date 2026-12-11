"""Home launcher banners: default TUISHI ASCII banner plus exact Miku and Teto video-sampled scrolling animations."""

from __future__ import annotations

import base64
import math
import zlib
from functools import lru_cache

from rich.color import Color
from rich.segment import Segment
from rich.style import Style
from rich.text import Text
from textual.strip import Strip

TUISHI_ASCII_BANNER = (
    "████████╗██╗   ██╗██╗███████╗██╗  ██╗██╗\n"
    "╚══██╔══╝██║   ██║██║██╔════╝██║  ██║██║\n"
    "   ██║   ██║   ██║██║███████╗███████║██║\n"
    "   ██║   ██║   ██║██║╚════██║██╔══██║██║\n"
    "   ██║   ╚██████╔╝██║███████║██║  ██║██║\n"
    "   ╚═╝    ╚═════╝ ╚═╝╚══════╝╚═╝  ╚═╝╚═╝"
)
_TUISHI_LINES = TUISHI_ASCII_BANNER.splitlines()

HOME_LOGO_MODES: tuple[str, ...] = ("tuishi", "tuishi-anim", "teto", "miku")

_SRC_COLS = 116
_SRC_ROWS = 15

# Zlib-compressed 116x15 RGB portrait grids sampled directly from miku.mp4 and teto.mp4 frames.
_MIKU_RGB_ZLIB = (
    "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"
)
_TETO_RGB_ZLIB = (
    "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"
)


@lru_cache(maxsize=4)
def _decode_source_grid(mode: str) -> tuple[tuple[tuple[int, int, int], ...], ...]:
    blob = _MIKU_RGB_ZLIB if mode == "miku" else _TETO_RGB_ZLIB
    raw = zlib.decompress(base64.b64decode(blob))
    grid: list[tuple[tuple[int, int, int], ...]] = []
    stride = _SRC_COLS * 3
    for y in range(_SRC_ROWS):
        base = y * stride
        row = tuple((raw[base + x * 3], raw[base + x * 3 + 1], raw[base + x * 3 + 2]) for x in range(_SRC_COLS))
        grid.append(row)
    return tuple(grid)


@lru_cache(maxsize=16)
def _scaled_grid(mode: str, cols: int, rows: int) -> tuple[tuple[tuple[int, int, int], ...], ...]:
    src = _decode_source_grid(mode)
    if cols == _SRC_COLS and rows == _SRC_ROWS:
        return src
    out = []
    for y in range(rows):
        sy = min(_SRC_ROWS - 1, int(y * _SRC_ROWS / rows))
        srow = src[sy]
        out.append(tuple(srow[min(_SRC_COLS - 1, int(x * _SRC_COLS / cols))] for x in range(cols)))
    return tuple(out)


@lru_cache(maxsize=64)
def _cached_portrait_frame(mode: str, cols: int, rows: int, shift: int) -> Text:
    word = "MIKU " if mode == "miku" else "TETO "
    wlen = len(word)
    grid = _scaled_grid(mode, cols, rows)
    text = Text()
    for y, row in enumerate(grid):
        for x, (r, g, b) in enumerate(row):
            ch = word[(x + shift) % wlen]
            text.append(ch, style=Style(color=Color.from_rgb(r, g, b), bold=True))
        if y < rows - 1:
            text.append("\n")
    return text


@lru_cache(maxsize=32)
def _cached_tuishi_wave_frame(step: int) -> Text:
    phase = (step % 24) * (2.0 * math.pi / 24.0)
    text = Text()
    for y, line in enumerate(_TUISHI_LINES):
        for x, ch in enumerate(line):
            if ch == " ":
                text.append(" ")
                continue
            wave = 0.5 + 0.5 * math.sin(x * 0.24 + y * 0.55 - phase)
            if ch == "█":
                # Shimmer smoothly between warm cream-gold and bright highlight white
                r = int(218 + 37 * wave)
                g = int(176 + 68 * wave)
                b = int(104 + 132 * wave)
                text.append(ch, style=Style(color=Color.from_rgb(r, g, b), bold=True))
            else:
                # Shadow/outline bevels pulse subtly in cool amber/slate contrast
                r = int(135 + 95 * wave)
                g = int(115 + 75 * wave)
                b = int(95 + 65 * wave)
                text.append(ch, style=Style(color=Color.from_rgb(r, g, b)))
        if y < len(_TUISHI_LINES) - 1:
            text.append("\n")
    return text


@lru_cache(maxsize=64)
def _cached_portrait_strips(mode: str, cols: int, rows: int, shift: int) -> tuple[Strip, ...]:
    word = "MIKU " if mode == "miku" else "TETO "
    wlen = len(word)
    grid = _scaled_grid(mode, cols, rows)
    out: list[Strip] = []
    for row in grid:
        segs: list[Segment] = []
        for x, (r, g, b) in enumerate(row):
            ch = word[(x + shift) % wlen]
            segs.append(Segment(ch, Style(color=Color.from_rgb(r, g, b), bold=True)))
        out.append(Strip(segs, cols))
    return tuple(out)


@lru_cache(maxsize=32)
def _cached_tuishi_wave_strips(step: int) -> tuple[Strip, ...]:
    phase = (step % 24) * (2.0 * math.pi / 24.0)
    out: list[Strip] = []
    for y, line in enumerate(_TUISHI_LINES):
        segs: list[Segment] = []
        for x, ch in enumerate(line):
            if ch == " ":
                segs.append(Segment(" "))
                continue
            wave = 0.5 + 0.5 * math.sin(x * 0.24 + y * 0.55 - phase)
            if ch == "█":
                r = int(218 + 37 * wave)
                g = int(176 + 68 * wave)
                b = int(104 + 132 * wave)
                segs.append(Segment(ch, Style(color=Color.from_rgb(r, g, b), bold=True)))
            else:
                r = int(135 + 95 * wave)
                g = int(115 + 75 * wave)
                b = int(95 + 65 * wave)
                segs.append(Segment(ch, Style(color=Color.from_rgb(r, g, b))))
        out.append(Strip(segs, len(line)))
    return tuple(out)


@lru_cache(maxsize=2)
def _cached_static_tuishi_strips() -> tuple[Strip, ...]:
    return tuple(Strip([Segment(line)], len(line)) for line in _TUISHI_LINES)


def render_home_banner_strips(
    mode: str,
    offset: float = 0.0,
    max_width: int = 116,
    max_rows: int = 13,
) -> tuple[tuple[Strip, ...], int]:
    """Return pre-cached Textual Strip tuple and column width for fast zero-stall rendering."""
    if mode == "tuishi-anim":
        return _cached_tuishi_wave_strips(int(offset) % 24), len(_TUISHI_LINES[0])
    if mode not in ("teto", "miku"):
        return _cached_static_tuishi_strips(), len(_TUISHI_LINES[0])
    cols = max(50, min(_SRC_COLS, max_width))
    rows = max(9, min(_SRC_ROWS, max_rows))
    return _cached_portrait_strips(mode, cols, rows, int(offset) % 5), cols


def render_home_banner(
    mode: str,
    offset: float = 0.0,
    max_width: int = 116,
    max_rows: int = 13,
) -> Text | str:
    """Return static TUISHI ASCII banner, animated TUISHI wave, or cached Miku/Teto frame."""
    if mode == "tuishi-anim":
        return _cached_tuishi_wave_frame(int(offset) % 24)
    if mode not in ("teto", "miku"):
        return TUISHI_ASCII_BANNER

    cols = max(50, min(_SRC_COLS, max_width))
    rows = max(9, min(_SRC_ROWS, max_rows))
    return _cached_portrait_frame(mode, cols, rows, int(offset) % 5)
