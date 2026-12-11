"""Theme palettes and live text/font style presets for tuishi."""

from __future__ import annotations

from textual.app import App
from textual.theme import Theme

TUISHI_THEMES: dict[str, tuple[dict[str, str], Theme]] = {
    "tuishi-zen": (
        {"tr": "Tuishi Zen (Minimal Beyaz/Koyu)", "en": "Tuishi Zen (Minimal White/Dark)"},
        Theme(
            name="tuishi-zen",
            primary="#e8eaed",
            secondary="#b8bcc4",
            accent="#c95b5b",
            warning="#d4b475",
            error="#c95b5b",
            success="#8fb89d",
            foreground="#e8eaed",
            background="#0c0c0d",
            surface="#121214",
            panel="#1b1b1e",
            dark=True,
        ),
    ),
    "nordic-frost": (
        {"tr": "Nordic Frost (Soğuk Mavi)", "en": "Nordic Frost (Cool Blue)"},
        Theme(
            name="nordic-frost",
            primary="#88c0d0",
            secondary="#81a1c1",
            accent="#5e81ac",
            warning="#ebcb8b",
            error="#bf616a",
            success="#a3be8c",
            foreground="#eceff4",
            background="#1b2029",
            surface="#232934",
            panel="#2b3240",
            dark=True,
        ),
    ),
    "tokyo-night": (
        {"tr": "Tokyo Night (Neon İndigo)", "en": "Tokyo Night (Neon Indigo)"},
        Theme(
            name="tokyo-night",
            primary="#7aa2f7",
            secondary="#7dcfff",
            accent="#bb9af7",
            warning="#e0af68",
            error="#f7768e",
            success="#9ece6a",
            foreground="#c0caf5",
            background="#16161e",
            surface="#1a1b26",
            panel="#24283b",
            dark=True,
        ),
    ),
    "gruvbox-warm": (
        {"tr": "Gruvbox Warm (Sıcak Amber)", "en": "Gruvbox Warm (Warm Amber)"},
        Theme(
            name="gruvbox-warm",
            primary="#d79921",
            secondary="#83a598",
            accent="#fe8019",
            warning="#fabd2f",
            error="#fb4934",
            success="#b8bb26",
            foreground="#ebdbb2",
            background="#1d2021",
            surface="#282828",
            panel="#32302f",
            dark=True,
        ),
    ),
    "rose-pine": (
        {"tr": "Rosé Pine (Yumuşak Gül)", "en": "Rosé Pine (Soft Rose)"},
        Theme(
            name="rose-pine",
            primary="#ebbcba",
            secondary="#9ccfd8",
            accent="#c4a7e7",
            warning="#f6c177",
            error="#eb6f92",
            success="#31748f",
            foreground="#e0def4",
            background="#191724",
            surface="#1f1d2e",
            panel="#26233a",
            dark=True,
        ),
    ),
    "matrix-mono": (
        {"tr": "Matrix Phosphor (Terminal Yeşili)", "en": "Matrix Phosphor (Terminal Green)"},
        Theme(
            name="matrix-mono",
            primary="#3ddc84",
            secondary="#26a65b",
            accent="#7ee787",
            warning="#f1c40f",
            error="#ff5f56",
            success="#3ddc84",
            foreground="#d4f7dc",
            background="#090d0a",
            surface="#0f1611",
            panel="#162119",
            dark=True,
        ),
    ),
    "tuishi-private": (
        {"tr": "Tuishi Özel (Krem Altın/Obsidyen)", "en": "Tuishi Private (Cream Gold/Obsidian)"},
        Theme(
            name="tuishi-private",
            primary="#ffe4a0",
            secondary="#ff9e44",
            accent="#ffcf6b",
            warning="#ffb347",
            error="#e06c75",
            success="#8fd48c",
            foreground="#f5ead4",
            background="#12100e",
            surface="#1c1814",
            panel="#252019",
            dark=True,
        ),
    ),
    "kasane-teto": (
        {"tr": "Kasane Teto (Kızıl/Vişne)", "en": "Kasane Teto (Crimson/Cherry)"},
        Theme(
            name="kasane-teto",
            primary="#f0385c",
            secondary="#ff7a92",
            accent="#ff4d6d",
            warning="#ff9e5e",
            error="#ff3355",
            success="#7cd49c",
            foreground="#f7e2e6",
            background="#14090d",
            surface="#200e14",
            panel="#2b131b",
            dark=True,
        ),
    ),
    "hatsune-miku": (
        {"tr": "Hatsune Miku (Turkuaz/Siyan)", "en": "Hatsune Miku (Teal/Cyan)"},
        Theme(
            name="hatsune-miku",
            primary="#39c5bb",
            secondary="#8be9f0",
            accent="#ff5588",
            warning="#f4c36a",
            error="#ff6b8b",
            success="#52e3a4",
            foreground="#e4f5f6",
            background="#0a1116",
            surface="#111c23",
            panel="#172630",
            dark=True,
        ),
    ),
}

TEXT_STYLE_PRESETS: dict[str, dict[str, str]] = {
    "modern-clean": {
        "tr": "Modern Clean — Dengeli boşluklar, net başlıklar",
        "en": "Modern Clean — Balanced spacing, crisp headers",
    },
    "bold-terminal": {
        "tr": "Bold Terminal — Kalın yazı tipi vurgusu ve güçlü kenarlıklar",
        "en": "Bold Terminal — Bold typography and strong borders",
    },
    "minimal-italic": {
        "tr": "Minimalist Zen — İtalik alt başlıklar ve sade görünüm",
        "en": "Minimalist Zen — Italic subtitles and clean borderless look",
    },
    "compact-mono": {
        "tr": "Compact Mono — Sıkı yerleşim ve keskin terminal çerçevesi",
        "en": "Compact Mono — Dense layout and classic ASCII frames",
    },
    "high-contrast": {
        "tr": "High Contrast — Maksimum okunabilirlik ve kalın vurgular",
        "en": "High Contrast — Maximum readability and sharp borders",
    },
}

TEXT_STYLE_CLASSES: tuple[str, ...] = tuple(f"style-{key}" for key in TEXT_STYLE_PRESETS)


def theme_label(theme_id: str, lang: str) -> str:
    labels, _ = TUISHI_THEMES[theme_id]
    return labels.get(lang, labels["tr"])


def theme_short_label(theme_id: str, lang: str) -> str:
    return theme_label(theme_id, lang).split(" (")[0].lower()


def style_label(style_id: str, lang: str) -> str:
    labels = TEXT_STYLE_PRESETS[style_id]
    return labels.get(lang, labels["tr"])


def register_all_themes(app: App) -> None:
    """Register every built-in tuishi theme with the Textual App instance."""
    for _, (_, theme) in TUISHI_THEMES.items():
        app.register_theme(theme)
