# tuishi

A cross-platform **TUI multiplexer & application hub** built with Python and [Textual](https://textual.textualize.io/). Run multiple embedded terminal sessions, built-in Python/Textual tools, and portable OS-specific TUI applications side by side in Chrome-style tabs.

<!--
Add your screenshots inside the `screenshots/` folder and uncomment the lines below (or drag images directly into GitHub's README editor):

![Tuishi Home](screenshots/home.png)
![Tuishi Session & Settings](screenshots/session.png)
-->

## Screenshots

> Add screenshots in [`screenshots/`](screenshots/) and link them here, e.g. `![Home Menu](screenshots/home.png)`.

## Features

- **Chrome-Style Multi-Tab Multiplexer:** Open multiple home menus, embedded TUI apps, shells, Settings, Logs, Scan, GitHub TUI Browser, App Manager, and Help in parallel tabs with keyboard switching (`Alt+Left` / `Alt+Right`) and `Ctrl+T` / `Ctrl+W`.
- **Embedded PTY + Native Console Hand-Off:** Runs interactive TUI applications inside an embedded ConPTY (Windows) / POSIX PTY (Linux & macOS) VT renderer with mouse & raw-key forwarding (`F4`), in-app fullscreen (`F6` / `F11`), and one-key native outer console launch (`Ctrl+F6`) for Sixel/Kitty graphics.
- **Per-App Environment Isolation:** Automatically injects each app's directory into `PATH` and isolates `XDG_CONFIG_HOME`, `XDG_STATE_HOME`, `XDG_DATA_HOME`, `APPDATA`, `LOCALAPPDATA`, and `TUISHI_LANG`.
- **Dynamic OS Discovery (`apps/<os>/`):** Automatically detects the host OS (`windows`, `linux`, `macos`, `android`, `ios`) and loads applications placed under the matching folder, plus supports manual OS override in Settings.
- **Built-in Tools (`tuishi-apps/`):**
  - `ai-agent` — Textual AI agent harness (`tuishi-apps/ai-agent/`, inspired by / adapted from `furky-hiroshi-ai-agent`).
  - `echo-repl` — Interactive bilingual (`EN`/`TR`) test console.
  - `system-info` — System & injected environment variable inspector.
- **App & Requirement Scanner (`Scan`):** Inspects installed apps, looks up upstream repositories/requirements, shows estimated missing download sizes, and installs missing dependencies with automatic `PATH`/`PYTHONPATH` wiring.
- **GitHub TUI Apps Browser:** Browses curated TUI lists (`justtuit`, `awesome-tuis`, `awesome-ratatui`, plus custom lists you can add/remove), displays stars/watching/forks/language/update dates, downloads OS-matching Release assets, and caches results locally (`.json.gz`).
- **App Installer & Factory Reset:** Install apps from folders or `.zip` / `.rar` / `.tar.gz` archives, remove installed apps, or reset runtime configs under `apps/` back to factory snapshots.
- **Live Appearance & Localization:** Instant English / Turkish UI switching, multiple color themes (including `Tuishi Private`, `Tuishi Zen`, `Nordic Frost`, `Tokyo Night`, `Gruvbox Warm`, `Rosé Pine`, `Matrix Phosphor`, `Kasane Teto`, `Hatsune Miku`), searchable text styles, and animated home banners.

## Installation

Python **3.11+** is required. Dependencies are split by operating system and are never auto-installed without your action — install only the file matching your platform:

### Windows
```bat
pip install -r windows-requirements.txt
```
- Uses Windows 10/11 built-in ConPTY (Windows Terminal recommended).
- Optional tools: `winget` (auto-install in Scan), `UnRAR` or `7-Zip` (for `.rar` archives).
- Quick start: run `python main.py` or double-click `tuishi.bat`.

### Linux
```bash
pip install -r linux-requirements.txt
```
- Uses Python's built-in POSIX `pty`, `termios`, and `fcntl` modules.
- Recommended system tools: `python3-pip`, `python3-venv`, `tar`, `unrar`.

### macOS
```bash
pip install -r macos-requirements.txt
```
- Uses Python's built-in POSIX `pty`, `termios`, and `fcntl` modules.
- Optional Homebrew tool: `brew install unar` (for `.rar` archives).

### Cross-platform shared file
```bash
pip install -r requirements.txt
```

## Project Structure

```text
tuishi/
├── main.py                  # Application entry point & tab/shell orchestration
├── tuishi_core/             # Config, ConPTY/PTY runner, VT screen, discovery, scanner, GitHub TUI browser
├── tuishi_ui/               # Textual views, widgets, themes, i18n (EN/TR), animated banners
├── tuishi-apps/             # Built-in Python/Textual tools (ai-agent, echo-repl, system-info)
├── apps/                    # OS-specific external apps (windows/, linux/, macos/, android/, ios/)
├── tuishi.bat               # Windows launcher script
├── windows-requirements.txt
├── linux-requirements.txt
├── macos-requirements.txt
└── requirements.txt
```

## Default Keyboard Shortcuts

All platform shortcuts can be customized in **Settings → Keyboard Shortcuts**:

| Shortcut | Action |
|---|---|
| `Ctrl+Q` | Quit tuishi |
| `Ctrl+T` | Open new Home tab |
| `Ctrl+W` | Close active tab |
| `Alt+Left` / `Alt+Right` | Previous / Next tab |
| `F2` | Open Settings |
| `F3` | Start / Stop active process |
| `F4` | Toggle raw key passthrough |
| `F5` | Refresh app lists |
| `F6` / `F11` | Toggle in-app fullscreen |
| `Ctrl+F6` | Launch in native outer console |

## Credits & License

- Built-in `tuishi-apps/ai-agent/` is included from the companion `furky-hiroshi-ai-agent` project.
- Licensed under the [GNU General Public License v3.0](LICENSE).
