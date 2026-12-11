# tuishi

A cross-platform **TUI multiplexer & application hub** built with Python and [Textual](https://textual.textualize.io/). Run multiple embedded terminal sessions, built-in Python/Textual tools, shells, and portable OS-specific TUI applications side by side in Chrome-style tabs.

## Screenshots

![Tuishi](screenshots/tuishi-github.png)

## Note from the Author

Tuishi is a personal learning project built as I am still early in my developer journey. Because of that, you may encounter rough edges or occasional bugs — and while it has been heavily used on **Windows**, **Linux, macOS, and other platforms have not yet been thoroughly tested across all environments**.

If you spot a bug, layout glitch, compatibility issue, or have an idea to make Tuishi better, please open an [Issue](../../issues) or share feedback. Every report helps me learn and improve Tuishi for everyone!

## How to Use

Tuishi is designed to be simple to set up and effortless to use — whether you want to browse and install community TUI tools or drop your own portable apps straight into a folder.

### 1. Installation & First Launch

Python **3.11+** is required. Dependencies are split cleanly by operating system and are never auto-installed without your permission — install only the requirements file for your platform:

#### Windows
```bat
pip install -r windows-requirements.txt
```
- Uses Windows 10/11 built-in ConPTY (Windows Terminal is recommended for best rendering and mouse support).
- Optional tools: `winget` (used for automatic requirement installs in Scan), `UnRAR` or `7-Zip` (to extract `.rar` app archives).
- Start Tuishi with `python main.py` or double-click `tuishi.bat`.

#### Linux
```bash
pip install -r linux-requirements.txt
```
- Uses Python's built-in POSIX `pty`, `termios`, and `fcntl` modules.
- Recommended system tools: `python3-pip`, `python3-venv`, `tar`, `unrar`.
- Start with `python3 main.py`.

#### macOS
```bash
pip install -r macos-requirements.txt
```
- Uses Python's built-in POSIX `pty`, `termios`, and `fcntl` modules.
- Optional Homebrew tool: `brew install unar` (for `.rar` archive extraction).
- Start with `python3 main.py`.

#### Shared cross-platform file
```bash
pip install -r requirements.txt
```

---

### 2. Navigating the Interface

- **Chrome-style tabs:** Click **`+`** in the top bar (or press `Ctrl+T`) to open a new Home tab, click **`×`** (or press `Ctrl+W`) to close a tab, and switch tabs anytime with `Alt+Left` / `Alt+Right`.
- **Keyboard navigation:** On Home, use `←` / `→` to move between the 3 columns (`tuishi general`, `tuishi apps`, `external apps`) and `↑` / `↓` to pick items. Press `↑` from the top row to jump into the tab bar, `←` / `→` to choose a tab, and `↓` to drop back down.
- **Screen & input modes inside running apps:**
  - `F3` — Start or stop the current app
  - `F4` — Toggle **Raw Keys** passthrough (forwards keys directly when an app needs raw terminal input)
  - `F6` / `F11` — Toggle **in-app fullscreen** (hides top/bottom bars to give the app maximum space)
  - `Ctrl+F6` — Hand the app over to your **native outer console** (useful for Sixel/Kitty high-resolution images or direct native mouse behavior; returns cleanly to Tuishi when closed)

---

### 3. Adding & Running External TUI Apps (`apps/<os>/`)

Tuishi's main purpose is acting as a **central multiplexer and launcher** for all your terminal apps. On first launch, Tuishi detects your operating system and automatically creates empty folders under `apps/`:

```text
apps/
├── windows/
├── linux/
├── macos/
├── android/
└── ios/
```

Adding external TUI applications takes seconds using **any of these 3 ways**:

1. **Download directly inside Tuishi (`github tui apps`):**
   - Open **github tui apps** from the `tuishi general` column.
   - Browse curated TUI repositories filtered for your OS, see stars, watchers, forks, language, and last update date.
   - Click **Download** on any release asset — Tuishi downloads, extracts, and places it straight into `apps/<your-os>/` and checks if any runtime dependencies are missing!
2. **Install from a local file or archive (`install / remove apps`):**
   - Open **install / remove apps** from Home.
   - Choose `External Apps (apps/<os>/)`, select your OS folder, and point to a local folder, `.zip`, `.rar`, `.tar.gz`, or executable.
   - Tuishi copies/extracts it automatically and offers to scan it for dependencies right away.
3. **Manual drop-in:**
   - Download any TUI program for your OS (for example from GitHub Releases).
   - Drop its folder or executable into the matching OS directory (e.g., `apps/windows/concord/` on Windows, or `apps/linux/myapp/` on Linux).
   - Return to Tuishi Home and press **`F5`** (Refresh) — it appears automatically under **External Apps**!

**Automatic Per-App Isolation:** Whenever you launch an external app inside Tuishi, its own directory is automatically added to `PATH` (so companion binaries like `mpv` placed next to an app work out of the box), and `XDG_CONFIG_HOME`, `XDG_STATE_HOME`, `XDG_DATA_HOME`, `APPDATA`, `LOCALAPPDATA`, and `TUISHI_LANG` are isolated per app folder.

---

### 4. Home Menu Sections Explained

#### Column 1 — `tuishi general`
- **`terminal`** — Detects shells installed on your system (Windows: `pwsh`, `powershell`, `cmd`, `git-bash`, `wsl`, `nu`; Linux/macOS: `/etc/shells` and `PATH` such as `bash`, `zsh`, `fish`) and opens a live terminal tab.
- **`scan`** — Inspects every app in `tuishi-apps/` and `apps/<os>/`, looks up upstream repository/website info, checks which requirements are installed or missing (with estimated download sizes), and lets you install missing items individually or in bulk with automatic `PATH`/`PYTHONPATH` wiring.
- **`github tui apps`** — Built-in catalog scanning curated GitHub TUI collections (saved locally in a compressed `.json.gz` cache for instant reopening; customize repository sources via **add / remove repo lists**).
- **`install / remove apps`** — Add new apps from folders/archives or cleanly delete installed apps.
- **`settings`** — Live customization hub:
  - Instant **English / Turkish** UI language switching
  - **Color palettes** (`Tuishi Private`, `Tuishi Zen`, `Nordic Frost`, `Tokyo Night`, `Gruvbox Warm`, `Rosé Pine`, `Matrix Phosphor`, `Kasane Teto`, `Hatsune Miku`, and more)
  - Searchable **font / text styles** with a live preview card
  - **Home banners** (`TUISHI` static, `TUISHI` animated light wave, `Kasane Teto`, `Hatsune Miku`)
  - Default launch mode (embedded vs fullscreen) & startup welcome screen toggle
  - OS detection override (`Auto-Detect` or manual target + re-detect)
  - Custom **keyboard shortcuts** editor
  - **Reset configs (factory defaults)** for `apps/` and **Restore Tuishi defaults**
  - Read-only **storage & disk usage** breakdown
- **`logs`** — Real-time platform and process log viewer (`RichLog`).
- **`help`** — Built-in reference guide, shortcut list, and per-OS dependency documentation.

#### Column 2 — `tuishi apps` (`tuishi-apps/`)
- **`ai-agent`** — Built-in Textual AI agent harness (`tuishi-apps/ai-agent/`).
- **`echo-repl`** — Interactive bilingual (`EN`/`TR`) REPL test console.
- **`system-info`** — System & injected environment variable inspector.
- Plus any custom Python/Textual tools you place inside `tuishi-apps/`.

#### Column 3 — `external apps` (`apps/<os>/`)
- Dynamically lists every portable or installed TUI application detected in your active OS folder.

---

## Default Keyboard Shortcuts

All platform shortcuts can be rebound anytime in **Settings → Keyboard Shortcuts**:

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

---

## Project Structure

```text
tuishi/
├── main.py                  # Application entry point & tab/shell orchestration
├── tuishi_core/             # Config, ConPTY/PTY runner, VT screen, discovery, scanner, GitHub browser
├── tuishi_ui/               # Textual views, widgets, themes, i18n (EN/TR), animated banners
├── tuishi-apps/             # Built-in Python/Textual tools (ai-agent, echo-repl, system-info)
├── apps/                    # OS-specific external apps (windows/, linux/, macos/, android/, ios/)
├── screenshots/             # Screenshots displayed in README
├── tuishi.bat               # Windows launcher script
├── windows-requirements.txt
├── linux-requirements.txt
├── macos-requirements.txt
├── requirements.txt
└── LICENSE                  # GNU GPL v3.0
```

---

## Credits & Acknowledgments

- **Special thanks to `LittleFurky`** *(my friend)* for introducing me to the world of TUIs, inspiring this project, and building the AI agent base included in `tuishi-apps/ai-agent/`.
- **Special thanks to the curated TUI repository maintainers**, whose lists sparked the idea for Tuishi's integrated browser and application hub:
  - [`handyutils/justtuit`](https://github.com/handyutils/justtuit)
  - [`rothgar/awesome-tuis`](https://github.com/rothgar/awesome-tuis)
  - [`ratatui/awesome-ratatui`](https://github.com/ratatui/awesome-ratatui)

## License

Licensed under the [GNU General Public License v3.0](LICENSE).
