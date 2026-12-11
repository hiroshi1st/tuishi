"""Dynamic application discovery for apps/<os>/ and tuishi-apps/."""

from __future__ import annotations

import json
import os
import re
import shutil
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Literal

from .config import APPS_DIR, TUISHI_APPS_DIR, detect_os

_IGNORED_SCAN_DIRS: frozenset[str] = frozenset(
    {
        ".config",
        ".state",
        ".data",
        ".cache",
        ".git",
        ".venv",
        "venv",
        "__pycache__",
        "node_modules",
        "state",
        "prompts",
        "memory",
        "journal",
        "requests",
        "skills",
        "themes",
    }
)

_HELPER_PENALTY_WORDS: tuple[str, ...] = (
    "generate_test",
    "uninstall",
    "unins0",
    "updater",
    "crashpad",
    "setup",
    "helper",
)

_PY_ENTRY_PRIORITY: dict[str, int] = {
    "main.py": 120,
    "agent.py": 115,
    "app.py": 110,
    "cli.py": 100,
    "run.py": 95,
    "tui.py": 80,
}

_PY_LOW_PRIORITY: frozenset[str] = frozenset({"core.py", "utils.py", "config.py", "setup.py"})

_STRIP_SUFFIX_RE = re.compile(
    r"(?:[-_](?:v?\d+(?:\.\d+)*(?:-[a-z0-9]+)?|x86_64|amd64|aarch64|arm64|x64|win32|win64|win|windows|pc|msvc|gnu|linux|macos|darwin|apple|unknown))+$",
    re.IGNORECASE,
)


@dataclass
class AppEntry:
    """Represents a discovered application or built-in tuishi tool."""

    id: str
    name: str
    folder_name: str
    source: Literal["os", "tuishi"]
    os_name: str
    directory: Path
    executable: Path | None
    command: list[str] = field(default_factory=list)
    kind: str = "binary"
    description: str = ""
    recommended_mode: Literal["embedded", "fullscreen"] = "embedded"

    @property
    def is_launchable(self) -> bool:
        return bool(self.command)


def _clean_display_name(raw_name: str) -> str:
    """Turn a release folder name into a readable title without hardcoding app names."""
    stem = raw_name
    if stem.lower().endswith(".exe"):
        stem = stem[:-4]
    # Repeatedly strip common arch/os/version suffixes for readability
    cleaned = stem
    for _ in range(4):
        nxt = _STRIP_SUFFIX_RE.sub("", cleaned)
        if nxt == cleaned or not nxt:
            break
        cleaned = nxt
    return cleaned or stem


def _is_posix_executable(path: Path) -> bool:
    if not path.is_file():
        return False
    if path.suffix.lower() in {".so", ".dylib", ".a", ".o", ".md", ".txt", ".json", ".toml", ".yaml", ".yml", ".conf"}:
        return False
    return os.access(path, os.X_OK)


def _score_candidate(path: Path, app_dir: Path, base_stem: str, os_name: str) -> int:
    """Rank potential entry executables inside an app directory."""
    rel = path.relative_to(app_dir)
    depth = len(rel.parts) - 1
    fname = path.name.lower()
    stem = path.stem.lower()
    suffix = path.suffix.lower()

    score = 0
    if os_name == "windows":
        if suffix == ".exe":
            score += 500
        elif suffix in (".bat", ".cmd"):
            score += 360
        elif suffix == ".ps1":
            score += 280
        elif suffix == ".py":
            score += 220
        else:
            return -1
    else:
        if suffix in (".appimage",):
            score += 480
        elif _is_posix_executable(path) and suffix == "":
            score += 500
        elif suffix == ".sh":
            score += 350
        elif suffix == ".py":
            score += 220
        elif _is_posix_executable(path):
            score += 400
        else:
            return -1

    # Prefer top-level files over nested subdirectories
    score -= depth * 45

    # Match against cleaned folder stem
    base_low = base_stem.lower()
    if stem == base_low:
        score += 180
    elif stem.startswith(base_low) or base_low.startswith(stem):
        score += 120

    # Python entrypoint conventions
    if suffix == ".py":
        score += _PY_ENTRY_PRIORITY.get(fname, 0)
        if fname in _PY_LOW_PRIORITY or fname.startswith("test_"):
            score -= 120

    # Deprioritize auxiliary helper binaries
    for word in _HELPER_PENALTY_WORDS:
        if word in fname:
            score -= 220

    return score


def _load_manifest(app_dir: Path) -> dict:
    manifest_path = app_dir / "tuishi.json"
    if manifest_path.is_file():
        try:
            data = json.loads(manifest_path.read_text(encoding="utf-8"))
            if isinstance(data, dict):
                return data
        except (OSError, json.JSONDecodeError):
            pass
    return {}


def _resolve_os_app(app_dir: Path, os_name: str) -> AppEntry:
    """Resolve executable and metadata dynamically for an app folder under apps/<os>/."""
    manifest = _load_manifest(app_dir)
    base_clean = _clean_display_name(app_dir.name)
    display_name = str(manifest.get("name") or base_clean)
    description = str(manifest.get("description") or "")
    extra_args = [str(a) for a in manifest.get("args", [])] if isinstance(manifest.get("args"), list) else []
    rec_mode = "fullscreen" if manifest.get("mode") == "fullscreen" else "embedded"

    # Explicit manifest entrypoint if supplied
    entry_rel = manifest.get("entry")
    if isinstance(entry_rel, str) and entry_rel.strip():
        candidate = (app_dir / entry_rel).resolve()
        if candidate.is_file():
            cmd, kind = _command_for_file(candidate, extra_args)
            return AppEntry(
                id=f"os:{os_name}:{app_dir.name}",
                name=display_name,
                folder_name=app_dir.name,
                source="os",
                os_name=os_name,
                directory=app_dir,
                executable=candidate,
                command=cmd,
                kind=kind,
                description=description or f"{os_name} app ({candidate.name})",
                recommended_mode=rec_mode,
            )

    # Dynamic recursive scan up to depth 2
    candidates: list[tuple[int, Path]] = []
    for root, dirs, files in os.walk(app_dir):
        root_path = Path(root)
        rel_parts = root_path.relative_to(app_dir).parts
        if len(rel_parts) >= 2:
            dirs[:] = []
        else:
            dirs[:] = [d for d in dirs if d not in _IGNORED_SCAN_DIRS]

        for fname in files:
            fpath = root_path / fname
            sc = _score_candidate(fpath, app_dir, base_clean, os_name)
            if sc > 0:
                candidates.append((sc, fpath))

    candidates.sort(key=lambda item: (-item[0], item[1].name.lower()))

    if candidates:
        best_exe = candidates[0][1]
        cmd, kind = _command_for_file(best_exe, extra_args)
        if not description:
            description = f"{best_exe.relative_to(app_dir).as_posix()} · {kind}"
        return AppEntry(
            id=f"os:{os_name}:{app_dir.name}",
            name=display_name,
            folder_name=app_dir.name,
            source="os",
            os_name=os_name,
            directory=app_dir,
            executable=best_exe,
            command=cmd,
            kind=kind,
            description=description,
            recommended_mode=rec_mode,
        )

    return AppEntry(
        id=f"os:{os_name}:{app_dir.name}",
        name=display_name,
        folder_name=app_dir.name,
        source="os",
        os_name=os_name,
        directory=app_dir,
        executable=None,
        command=[],
        kind="missing",
        description="No runnable executable found",
        recommended_mode="embedded",
    )


def _command_for_file(executable: Path, extra_args: list[str] | None = None) -> tuple[list[str], str]:
    args = extra_args or []
    suffix = executable.suffix.lower()
    if suffix == ".py":
        return [sys.executable, str(executable), *args], "python"
    if suffix == ".ps1":
        return ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(executable), *args], "powershell"
    if suffix in (".bat", ".cmd"):
        return ["cmd", "/c", str(executable), *args], "batch"
    if suffix == ".sh":
        return ["bash", str(executable), *args], "shell"
    return [str(executable), *args], "binary"


def _extract_py_description(py_path: Path) -> str:
    """Read first line of module docstring or '# description:' comment."""
    try:
        text = py_path.read_text(encoding="utf-8", errors="ignore")[:1024]
    except OSError:
        return ""
    for line in text.splitlines():
        s = line.strip()
        if not s:
            continue
        if s.startswith("#"):
            clean = s.lstrip("#").strip()
            if clean:
                return clean
            continue
        if s.startswith(('"""', "'''")):
            quote = s[:3]
            inner = s[3:]
            if quote in inner:
                inner = inner.split(quote, 1)[0]
            return inner.strip()
        break
    return ""


def discover_os_apps(os_name: str | None = None) -> list[AppEntry]:
    """Dynamically scan apps/<os_name>/ and return sorted AppEntry objects."""
    target_os = os_name or detect_os()
    os_dir = APPS_DIR / target_os
    if not os_dir.exists():
        return []

    apps: list[AppEntry] = []
    for entry in sorted(os_dir.iterdir(), key=lambda p: p.name.lower()):
        if entry.name.startswith("."):
            continue
        if entry.is_dir():
            apps.append(_resolve_os_app(entry, target_os))
        elif entry.is_file():
            cmd, kind = _command_for_file(entry)
            if kind != "binary" or entry.suffix.lower() == ".exe" or _is_posix_executable(entry):
                apps.append(
                    AppEntry(
                        id=f"os:{target_os}:{entry.name}",
                        name=_clean_display_name(entry.name),
                        folder_name=entry.name,
                        source="os",
                        os_name=target_os,
                        directory=os_dir,
                        executable=entry,
                        command=cmd,
                        kind=kind,
                        description=f"{entry.name} · {kind}",
                    )
                )
    return apps


def discover_tuishi_apps() -> list[AppEntry]:
    """Dynamically scan tuishi-apps/ for custom Python/Textual TUI tools."""
    if not TUISHI_APPS_DIR.exists():
        return []

    tools: list[AppEntry] = []
    for entry in sorted(TUISHI_APPS_DIR.iterdir(), key=lambda p: p.name.lower()):
        if entry.name.startswith((".", "_")):
            continue
        if entry.is_file() and entry.suffix.lower() == ".py":
            desc = _extract_py_description(entry) or f"Custom tuishi tool ({entry.name})"
            tools.append(
                AppEntry(
                    id=f"tuishi:{entry.stem}",
                    name=entry.stem.replace("_", " ").replace("-", " ").title(),
                    folder_name=entry.name,
                    source="tuishi",
                    os_name="cross-platform",
                    directory=TUISHI_APPS_DIR,
                    executable=entry,
                    command=[sys.executable, str(entry)],
                    kind="python",
                    description=desc,
                    recommended_mode="embedded",
                )
            )
        elif entry.is_dir():
            manifest = _load_manifest(entry)
            explicit_entry = manifest.get("entry")
            main_candidate: Path | None = None
            if isinstance(explicit_entry, str) and explicit_entry.strip():
                cand = (entry / explicit_entry).resolve()
                if cand.is_file():
                    main_candidate = cand

            if main_candidate is None:
                py_candidates: list[tuple[int, Path]] = []
                for p in sorted(entry.iterdir(), key=lambda x: x.name.lower()):
                    if not p.is_file() or p.suffix.lower() != ".py":
                        continue
                    fname = p.name.lower()
                    if fname.startswith("test_") or fname in _PY_LOW_PRIORITY:
                        continue
                    score = _PY_ENTRY_PRIORITY.get(fname, 40)
                    if fname == "__main__.py":
                        score = 118
                    py_candidates.append((score, p))
                py_candidates.sort(key=lambda item: (-item[0], item[1].name.lower()))
                if py_candidates:
                    main_candidate = py_candidates[0][1]

            if main_candidate is not None and main_candidate.is_file():
                desc = str(manifest.get("description") or _extract_py_description(main_candidate) or f"Custom tuishi tool ({main_candidate.name})")
                tools.append(
                    AppEntry(
                        id=f"tuishi:{entry.name}",
                        name=str(manifest.get("name") or entry.name),
                        folder_name=entry.name,
                        source="tuishi",
                        os_name="cross-platform",
                        directory=entry,
                        executable=main_candidate,
                        command=[sys.executable, str(main_candidate)],
                        kind="python",
                        description=desc,
                        recommended_mode="fullscreen" if manifest.get("mode") == "fullscreen" else "embedded",
                    )
                )
    return tools


def discover_all_apps(os_name: str | None = None) -> tuple[list[AppEntry], list[AppEntry]]:
    """Return (tuishi_apps, os_apps) dynamically discovered from disk."""
    return discover_tuishi_apps(), discover_os_apps(os_name)


@dataclass
class ShellOption:
    """Represents a detected interactive shell/terminal available to launch inside a tuishi tab."""

    id: str
    name: str
    executable: Path
    command: list[str]
    detail: str = ""


def discover_available_shells() -> list[ShellOption]:
    """Detect all installed interactive shells/CLI terminals on Windows, Linux, or macOS."""
    found: list[ShellOption] = []
    seen_paths: set[str] = set()

    def _add(opt_id: str, name: str, raw_exe: str | Path | None, args: list[str] | None = None) -> None:
        if not raw_exe:
            return
        p = Path(raw_exe)
        if not p.is_file():
            return
        try:
            key = str(p.resolve()).lower()
        except OSError:
            key = str(p).lower()
        if key in seen_paths:
            return
        seen_paths.add(key)
        cmd = [str(p), *(args or [])]
        found.append(ShellOption(id=opt_id, name=name, executable=p, command=cmd, detail=str(p)))

    if os.name == "nt":
        # 1. Windows PowerShell & PowerShell 7
        ps7 = shutil.which("pwsh.exe") or (
            r"C:\Program Files\PowerShell\7\pwsh.exe"
            if Path(r"C:\Program Files\PowerShell\7\pwsh.exe").is_file()
            else None
        )
        _add("pwsh", "PowerShell 7 (pwsh)", ps7, ["-NoLogo"])
        _add("powershell", "Windows PowerShell", shutil.which("powershell.exe"), ["-NoLogo"])

        # 2. Windows Command Prompt (cmd.exe with UTF-8 codepage for clean ConPTY output)
        comspec = os.environ.get("COMSPEC")
        cmd_path = (
            shutil.which("cmd.exe")
            or (comspec if comspec and Path(comspec).is_file() else None)
            or (r"C:\Windows\System32\cmd.exe" if Path(r"C:\Windows\System32\cmd.exe").is_file() else None)
        )
        _add("cmd", "Command Prompt (cmd)", cmd_path, ["/K", "chcp 65001 >nul"])

        # 3. Git Bash (prefer real Git install over System32 WSL bash stub)
        git_bash_candidates = (
            r"C:\Program Files\Git\bin\bash.exe",
            r"C:\Program Files\Git\usr\bin\bash.exe",
            r"C:\Program Files (x86)\Git\bin\bash.exe",
        )
        git_bash = next((c for c in git_bash_candidates if Path(c).is_file()), None)
        if git_bash is None:
            w_bash = shutil.which("bash.exe")
            if w_bash and "system32" not in w_bash.lower():
                git_bash = w_bash
        _add("git-bash", "Git Bash", git_bash, ["--login", "-i"])

        # 4. WSL (only if Windows Subsystem for Linux exists and isn't just an unconfigured stub)
        wsl_exe = shutil.which("wsl.exe")
        if wsl_exe and Path(r"C:\Users", os.environ.get("USERNAME", ""), "AppData", "Local", "Microsoft", "WindowsApps").exists():
            # Include wsl.exe if Microsoft Store / system WSL binary is present
            _add("wsl", "WSL (Linux Shell)", wsl_exe, [])

        # 5. Nushell (cross-platform modern shell if installed)
        _add("nu", "Nushell (nu)", shutil.which("nu.exe"), [])
    else:
        # Unix (Linux / macOS / BSD): check $SHELL first, then /etc/shells, then well-known shells
        friendly_names = {
            "bash": "Bash",
            "zsh": "Zsh",
            "fish": "Fish",
            "sh": "POSIX sh",
            "dash": "Dash (sh)",
            "nu": "Nushell (nu)",
            "pwsh": "PowerShell (pwsh)",
            "elvish": "Elvish",
            "xonsh": "Xonsh",
            "ash": "Ash (BusyBox)",
        }
        candidates: list[str] = []
        env_sh = os.environ.get("SHELL", "").strip()
        if env_sh:
            candidates.append(env_sh)
        etc_shells = Path("/etc/shells")
        if etc_shells.is_file():
            try:
                for line in etc_shells.read_text(encoding="utf-8", errors="ignore").splitlines():
                    s = line.strip()
                    if s and not s.startswith("#"):
                        candidates.append(s)
            except OSError:
                pass
        for name in ("bash", "zsh", "fish", "nu", "pwsh", "elvish", "xonsh", "dash", "sh"):
            resolved = shutil.which(name)
            if resolved:
                candidates.append(resolved)

        for raw in candidates:
            p = Path(raw)
            base = p.name.lower()
            if "nologin" in base or "false" in base:
                continue
            label = friendly_names.get(base, base)
            _add(base, label, p, [])

    return found
