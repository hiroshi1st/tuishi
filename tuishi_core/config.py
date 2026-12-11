"""Configuration, OS detection, directory provisioning, and factory reset logic."""

from __future__ import annotations

import json
import os
import platform
import shutil
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

ROOT_DIR = Path(__file__).resolve().parent.parent
APPS_DIR = ROOT_DIR / "apps"
TUISHI_APPS_DIR = ROOT_DIR / "tuishi-apps"
SETTINGS_PATH = ROOT_DIR / "tuishi_settings.json"
BACKUP_DIR = ROOT_DIR / ".tuishi_factory_defaults"

KNOWN_OS_FOLDERS: tuple[str, ...] = (
    "windows",
    "linux",
    "macos",
    "android",
    "ios",
)

# Directories created at runtime by XDG variables or embedded tools inside an app folder.
_RUNTIME_STATE_DIRS: tuple[str, ...] = (
    ".config",
    ".state",
    ".data",
    ".cache",
    "state",
    "journal",
    "requests",
)

# Config-like file extensions eligible for factory-default snapshotting.
_CONFIG_EXTENSIONS: frozenset[str] = frozenset(
    {".conf", ".ini", ".toml", ".yaml", ".yml", ".json", ".cfg", ".properties", ".md"}
)
_MAX_BACKUP_FILE_BYTES = 512 * 1024

DEFAULT_KEYBINDINGS: dict[str, str] = {
    "quit": "ctrl+q",
    "new_tab": "ctrl+t",
    "close_tab": "ctrl+w",
    "prev_tab": "alt+left",
    "next_tab": "alt+right",
    "open_settings": "f2",
    "toggle_process": "f3",
    "toggle_raw": "f4",
    "refresh_apps": "f5",
    "fullscreen": "f6",
    "native_console": "ctrl+f6",
}

DEFAULT_GITHUB_CURATED_LISTS: tuple[str, ...] = (
    "handyutils/justtuit",
    "rothgar/awesome-tuis",
    "ratatui/awesome-ratatui",
)

DEFAULT_SETTINGS: dict[str, Any] = {
    "theme": "tuishi-private",
    "text_style": "modern-clean",
    "home_logo": "tuishi-anim",
    "language": "en",
    "show_welcome": True,
    "default_launch_mode": "embedded",
    "keybindings": dict(DEFAULT_KEYBINDINGS),
    "github_curated_lists": list(DEFAULT_GITHUB_CURATED_LISTS),
    "os_override": "auto",
}


@dataclass
class ResetReport:
    """Summary of a factory-reset sweep across apps/."""

    apps_scanned: int = 0
    dirs_cleaned: int = 0
    files_restored: int = 0
    files_removed: int = 0
    errors: list[str] = field(default_factory=list)


def detect_host_os() -> str:
    """Detect the real host operating system normalized to an apps/<os> folder name."""
    sys_name = platform.system().lower()
    if sys_name == "windows":
        return "windows"
    if sys_name == "darwin":
        return "macos"
    if sys_name == "linux":
        if hasattr(sys, "getandroidapilevel") or os.environ.get("ANDROID_ROOT"):
            return "android"
        return "linux"
    return sys_name or "linux"


def detect_os() -> str:
    """Return active OS target (user override from settings if set, else real host OS)."""
    if SETTINGS_PATH.is_file():
        try:
            raw = json.loads(SETTINGS_PATH.read_text(encoding="utf-8"))
            if isinstance(raw, dict):
                ov = str(raw.get("os_override", "auto")).strip().lower()
                if ov and ov != "auto" and ov in KNOWN_OS_FOLDERS:
                    return ov
        except (OSError, json.JSONDecodeError):
            pass
    return detect_host_os()


def ensure_directories() -> dict[str, Path]:
    """Create apps/, OS subdirectories, tuishi-apps/, and factory-backup root."""
    APPS_DIR.mkdir(parents=True, exist_ok=True)
    TUISHI_APPS_DIR.mkdir(parents=True, exist_ok=True)
    BACKUP_DIR.mkdir(parents=True, exist_ok=True)

    detected = detect_os()
    os_names = list(KNOWN_OS_FOLDERS)
    if detected not in os_names:
        os_names.append(detected)

    created: dict[str, Path] = {}
    for os_name in os_names:
        path = APPS_DIR / os_name
        path.mkdir(parents=True, exist_ok=True)
        created[os_name] = path
    return created


def load_settings() -> dict[str, Any]:
    """Load persistent tuishi settings merged with defaults."""
    settings = dict(DEFAULT_SETTINGS)
    settings["keybindings"] = dict(DEFAULT_KEYBINDINGS)
    if SETTINGS_PATH.exists():
        try:
            raw = json.loads(SETTINGS_PATH.read_text(encoding="utf-8"))
            if isinstance(raw, dict):
                kb = raw.get("keybindings")
                settings.update(raw)
                merged_kb = dict(DEFAULT_KEYBINDINGS)
                if isinstance(kb, dict):
                    for k, v in kb.items():
                        if k in merged_kb and isinstance(v, str) and v.strip():
                            merged_kb[k] = v.strip().lower()
                settings["keybindings"] = merged_kb
                if settings.get("home_logo") not in ("tuishi", "tuishi-anim", "teto", "miku"):
                    settings["home_logo"] = "tuishi-anim"
                raw_lists = raw.get("github_curated_lists")
                if isinstance(raw_lists, list):
                    settings["github_curated_lists"] = [
                        str(x).strip() for x in raw_lists if isinstance(x, str) and "/" in x.strip()
                    ]
                else:
                    settings["github_curated_lists"] = list(DEFAULT_GITHUB_CURATED_LISTS)
                ov = str(raw.get("os_override", "auto")).strip().lower()
                settings["os_override"] = ov if ov in ("auto", *KNOWN_OS_FOLDERS) else "auto"
        except (OSError, json.JSONDecodeError):
            pass
    return settings


def save_settings(settings: dict[str, Any]) -> None:
    """Persist tuishi settings atomically to disk."""
    merged = dict(DEFAULT_SETTINGS)
    merged.update(settings)
    tmp_path = SETTINGS_PATH.with_suffix(".tmp")
    tmp_path.write_text(json.dumps(merged, indent=2, ensure_ascii=False), encoding="utf-8")
    tmp_path.replace(SETTINGS_PATH)


def _iter_app_dirs() -> list[tuple[str, Path]]:
    """Yield (os_name, app_dir) for every subdirectory inside apps/<os>/."""
    if not APPS_DIR.exists():
        return []
    result: list[tuple[str, Path]] = []
    for os_dir in sorted(APPS_DIR.iterdir(), key=lambda p: p.name.lower()):
        if not os_dir.is_dir():
            continue
        for app_dir in sorted(os_dir.iterdir(), key=lambda p: p.name.lower()):
            if app_dir.is_dir():
                result.append((os_dir.name, app_dir))
    return result


def snapshot_factory_defaults(force: bool = False) -> int:
    """Capture pristine initial config files for apps that have not yet been snapshotted."""
    BACKUP_DIR.mkdir(parents=True, exist_ok=True)
    snapshotted = 0
    for os_name, app_dir in _iter_app_dirs():
        app_backup = BACKUP_DIR / os_name / app_dir.name
        marker = app_backup / ".snapshot_manifest.json"
        if marker.exists() and not force:
            continue
        if app_backup.exists():
            shutil.rmtree(app_backup, ignore_errors=True)
        app_backup.mkdir(parents=True, exist_ok=True)

        tracked_files: list[str] = []
        for root, dirs, files in os.walk(app_dir):
            root_path = Path(root)
            rel_root = root_path.relative_to(app_dir)
            # Skip runtime XDG folders if any already exist
            dirs[:] = [
                d
                for d in dirs
                if d not in _RUNTIME_STATE_DIRS and d not in {"__pycache__", ".git", ".venv", "venv"}
            ]
            for fname in files:
                fpath = root_path / fname
                if fpath.suffix.lower() not in _CONFIG_EXTENSIONS:
                    continue
                try:
                    if fpath.stat().st_size > _MAX_BACKUP_FILE_BYTES:
                        continue
                except OSError:
                    continue
                rel_file = rel_root / fname
                target = app_backup / "files" / rel_file
                target.parent.mkdir(parents=True, exist_ok=True)
                try:
                    shutil.copy2(fpath, target)
                    tracked_files.append(rel_file.as_posix())
                except OSError:
                    continue

        manifest = {"tracked_files": tracked_files}
        marker.write_text(json.dumps(manifest, indent=2), encoding="utf-8")
        snapshotted += 1
    return snapshotted


def reset_all_app_configs() -> ResetReport:
    """Reset all apps inside apps/ back to factory defaults."""
    report = ResetReport()
    for os_name, app_dir in _iter_app_dirs():
        report.apps_scanned += 1
        # 1. Remove runtime XDG & state directories inside each app folder
        for dirname in _RUNTIME_STATE_DIRS:
            target_dir = app_dir / dirname
            if target_dir.exists() and target_dir.is_dir():
                try:
                    shutil.rmtree(target_dir)
                    report.dirs_cleaned += 1
                except OSError as exc:
                    report.errors.append(f"{app_dir.name}/{dirname}: {exc}")

        # 2. Remove generated runtime config.json if an example or snapshot didn't include it
        app_backup = BACKUP_DIR / os_name / app_dir.name
        marker = app_backup / ".snapshot_manifest.json"
        tracked: set[str] = set()
        if marker.exists():
            try:
                manifest = json.loads(marker.read_text(encoding="utf-8"))
                tracked = set(manifest.get("tracked_files", []))
            except (OSError, json.JSONDecodeError):
                tracked = set()

        # Clean runtime config.json when not part of factory defaults (e.g. ai-agent)
        runtime_cfg = app_dir / "config.json"
        if runtime_cfg.exists() and "config.json" not in tracked:
            try:
                runtime_cfg.unlink()
                report.files_removed += 1
            except OSError as exc:
                report.errors.append(f"{app_dir.name}/config.json: {exc}")

        # 3. Restore original snapshotted config files
        files_backup_root = app_backup / "files"
        if files_backup_root.exists():
            for rel_posix in tracked:
                src = files_backup_root / rel_posix
                dst = app_dir / rel_posix
                if src.exists():
                    try:
                        dst.parent.mkdir(parents=True, exist_ok=True)
                        shutil.copy2(src, dst)
                        report.files_restored += 1
                    except OSError as exc:
                        report.errors.append(f"{app_dir.name}/{rel_posix}: {exc}")

    return report
