"""Disk footprint calculation, byte formatting, and tracked requirement ledger for tuishi."""

from __future__ import annotations

import json
import os
from dataclasses import dataclass, field
from pathlib import Path

from .config import APPS_DIR, BACKUP_DIR, ROOT_DIR, TUISHI_APPS_DIR

_LEDGER_PATH = ROOT_DIR / ".tuishi_cache" / "installed_reqs_ledger.json"

_EXCLUDED_TOP_DIRS: frozenset[str] = frozenset(
    {
        "apps",
        "tuishi-apps",
        ".tuishi_factory_defaults",
        ".git",
        ".venv",
        "venv",
        "__pycache__",
        ".pytest_cache",
    }
)


@dataclass
class DiskBreakdown:
    """Read-only storage footprint summary for tuishi, installed apps, and requirements."""

    tuishi_core_bytes: int = 0
    tuishi_apps_bytes: int = 0
    tuishi_apps_count: int = 0
    external_apps_bytes: int = 0
    external_apps_count: int = 0
    local_deps_bytes: int = 0
    tracked_sys_deps_bytes: int = 0
    tracked_deps_count: int = 0
    backup_cache_bytes: int = 0
    top_apps: list[tuple[str, int]] = field(default_factory=list)

    @property
    def requirements_bytes(self) -> int:
        return self.local_deps_bytes + self.tracked_sys_deps_bytes

    @property
    def total_bytes(self) -> int:
        return (
            self.tuishi_core_bytes
            + self.tuishi_apps_bytes
            + self.external_apps_bytes
            + self.requirements_bytes
            + self.backup_cache_bytes
        )


def format_bytes(num_bytes: int | float | None, *, approx: bool = False) -> str:
    """Format a byte count cleanly into B / KB / MB / GB."""
    if num_bytes is None or num_bytes < 0:
        return "?"
    prefix = "~" if approx else ""
    val = float(num_bytes)
    if val < 1024:
        return f"{prefix}{int(val)} B"
    if val < 1024 * 1024:
        return f"{prefix}{val / 1024:.0f} KB"
    if val < 1024 * 1024 * 1024:
        return f"{prefix}{val / (1024 * 1024):.1f} MB"
    return f"{prefix}{val / (1024 * 1024 * 1024):.2f} GB"


def dir_size_bytes(path: Path, *, exclude_dir_name: str | None = None) -> int:
    """Recursively measure regular file sizes inside path safely without following symlinks."""
    if not path.is_dir():
        try:
            return path.stat().st_size if path.is_file() else 0
        except OSError:
            return 0
    total = 0
    stack: list[Path] = [path]
    while stack:
        cur = stack.pop()
        try:
            with os.scandir(cur) as it:
                for entry in it:
                    try:
                        if entry.is_symlink():
                            continue
                        if entry.is_dir(follow_symlinks=False):
                            if exclude_dir_name and entry.name == exclude_dir_name:
                                continue
                            stack.append(Path(entry.path))
                        elif entry.is_file(follow_symlinks=False):
                            total += entry.stat(follow_symlinks=False).st_size
                    except OSError:
                        continue
        except OSError:
            continue
    return total


def _load_ledger() -> dict[str, dict]:
    if not _LEDGER_PATH.is_file():
        return {}
    try:
        raw = json.loads(_LEDGER_PATH.read_text(encoding="utf-8"))
        return raw if isinstance(raw, dict) else {}
    except (OSError, ValueError):
        return {}


def record_installed_requirement(
    name: str,
    kind: str,
    *,
    scope: str,  # "local" | "system"
    app_id: str,
    size_bytes: int,
) -> None:
    """Persist a requirement installed via tuishi so Settings storage stats reflect its footprint."""
    try:
        data = _load_ledger()
        key = f"{scope}:{kind}:{name.lower()}"
        existing = data.get(key, {})
        apps = list(existing.get("apps", []))
        if app_id not in apps:
            apps.append(app_id)
        data[key] = {
            "name": name,
            "kind": kind,
            "scope": scope,
            "size_bytes": max(int(size_bytes), int(existing.get("size_bytes", 0))),
            "apps": apps,
        }
        _LEDGER_PATH.parent.mkdir(parents=True, exist_ok=True)
        tmp = _LEDGER_PATH.with_suffix(".tmp")
        tmp.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")
        tmp.replace(_LEDGER_PATH)
    except OSError:
        pass


def collect_disk_usage() -> DiskBreakdown:
    """Measure tuishi core, tuishi-apps, external apps, backups, and requirement footprints without double counting."""
    bd = DiskBreakdown()

    # 1. Tuishi core + cache + settings (excluding app directories and backups)
    if ROOT_DIR.is_dir():
        try:
            with os.scandir(ROOT_DIR) as it:
                for entry in it:
                    try:
                        if entry.is_symlink():
                            continue
                        if entry.is_dir(follow_symlinks=False):
                            if entry.name in _EXCLUDED_TOP_DIRS:
                                continue
                            bd.tuishi_core_bytes += dir_size_bytes(Path(entry.path), exclude_dir_name="__pycache__")
                        elif entry.is_file(follow_symlinks=False):
                            bd.tuishi_core_bytes += entry.stat(follow_symlinks=False).st_size
                    except OSError:
                        continue
        except OSError:
            pass

    if BACKUP_DIR.is_dir():
        bd.backup_cache_bytes = dir_size_bytes(BACKUP_DIR)

    app_sizes: list[tuple[str, int]] = []
    local_deps_count = 0

    # 2. tuishi-apps/ (splitting .deps from app files to avoid double counting)
    if TUISHI_APPS_DIR.is_dir():
        for child in sorted(TUISHI_APPS_DIR.iterdir(), key=lambda p: p.name.lower()):
            if not child.is_dir() or child.name.startswith("."):
                continue
            bd.tuishi_apps_count += 1
            app_only = dir_size_bytes(child, exclude_dir_name=".deps")
            deps_only = dir_size_bytes(child / ".deps")
            if deps_only > 0:
                local_deps_count += 1
            bd.tuishi_apps_bytes += app_only
            bd.local_deps_bytes += deps_only
            app_sizes.append((f"tuishi-apps/{child.name}", app_only + deps_only))

    # 3. apps/<os>/<app> (splitting .deps from app files)
    if APPS_DIR.is_dir():
        for os_dir in sorted(APPS_DIR.iterdir(), key=lambda p: p.name.lower()):
            if not os_dir.is_dir():
                continue
            for app_dir in sorted(os_dir.iterdir(), key=lambda p: p.name.lower()):
                if not app_dir.is_dir():
                    continue
                bd.external_apps_count += 1
                app_only = dir_size_bytes(app_dir, exclude_dir_name=".deps")
                deps_only = dir_size_bytes(app_dir / ".deps")
                if deps_only > 0:
                    local_deps_count += 1
                bd.external_apps_bytes += app_only
                bd.local_deps_bytes += deps_only
                app_sizes.append((f"{os_dir.name}/{app_dir.name}", app_only + deps_only))

    # 4. System-wide requirements installed via tuishi (winget/etc.) from ledger
    ledger = _load_ledger()
    sys_count = 0
    for item in ledger.values():
        if isinstance(item, dict) and item.get("scope") == "system":
            sz = int(item.get("size_bytes", 0))
            if sz > 0:
                bd.tracked_sys_deps_bytes += sz
                sys_count += 1

    bd.tracked_deps_count = local_deps_count + sys_count
    app_sizes.sort(key=lambda x: x[1], reverse=True)
    bd.top_apps = [(name, sz) for name, sz in app_sizes[:4] if sz > 0]
    return bd
