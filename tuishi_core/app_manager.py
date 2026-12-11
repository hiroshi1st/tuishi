"""Cross-platform application installer (folder/zip/tar/rar/binary) and remover for tuishi."""

from __future__ import annotations

import os
import shutil
import stat
import subprocess
import tarfile
import tempfile
import zipfile
from pathlib import Path
from typing import Literal

from .config import APPS_DIR, BACKUP_DIR, KNOWN_OS_FOLDERS, TUISHI_APPS_DIR, detect_os, snapshot_factory_defaults
from .discovery import AppEntry


def list_os_targets() -> list[str]:
    """Return all target OS folder names (dynamically combining KNOWN_OS_FOLDERS and existing apps/<os>)."""
    names: list[str] = list(KNOWN_OS_FOLDERS)
    if APPS_DIR.is_dir():
        for p in sorted(APPS_DIR.iterdir(), key=lambda x: x.name.lower()):
            if p.is_dir() and p.name not in names:
                names.append(p.name)
    cur = detect_os()
    if cur not in names:
        names.append(cur)
    return names


def _ensure_posix_executables(app_dir: Path) -> None:
    """Ensure scripts and native binaries inside app_dir have executable permission on POSIX hosts."""
    if os.name == "nt" or not app_dir.is_dir():
        return
    for root, _, files in os.walk(app_dir):
        for fname in files:
            fpath = Path(root) / fname
            ext = fpath.suffix.lower()
            mark_exec = ext in {".sh", ".py", ".bin", ".run", ".appimage"}
            if not mark_exec and not ext:
                try:
                    with open(fpath, "rb") as fh:
                        magic = fh.read(4)
                    if magic[:4] == b"\x7fELF" or magic[:2] == b"#!":
                        mark_exec = True
                except OSError:
                    pass
            if mark_exec:
                try:
                    mode = fpath.stat().st_mode
                    fpath.chmod(mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)
                except OSError:
                    pass


def _safe_extract_zip(archive: Path, out_dir: Path) -> None:
    root_resolved = out_dir.resolve()
    with zipfile.ZipFile(archive, "r") as zf:
        for member in zf.infolist():
            dest = (out_dir / member.filename).resolve()
            if not str(dest).startswith(str(root_resolved)):
                raise ValueError(f"Unsafe zip entry path: {member.filename}")
        zf.extractall(out_dir)


def _safe_extract_tar(archive: Path, out_dir: Path) -> None:
    root_resolved = out_dir.resolve()
    with tarfile.open(archive, "r:*") as tf:
        for member in tf.getmembers():
            dest = (out_dir / member.name).resolve()
            if not str(dest).startswith(str(root_resolved)):
                raise ValueError(f"Unsafe tar entry path: {member.name}")
        tf.extractall(out_dir)


def _extract_rar(archive: Path, out_dir: Path) -> None:
    # Try Python rarfile first if installed
    try:
        import rarfile  # type: ignore

        with rarfile.RarFile(archive) as rf:
            rf.extractall(out_dir)
        return
    except ImportError:
        pass

    cmds: list[list[str]] = []
    if shutil.which("unrar"):
        cmds.append(["unrar", "x", "-o+", str(archive), str(out_dir)])
    if shutil.which("7z"):
        cmds.append(["7z", "x", "-y", f"-o{out_dir}", str(archive)])
    if shutil.which("rar"):
        cmds.append(["rar", "x", "-o+", str(archive), str(out_dir)])
    if shutil.which("tar"):
        # bsdtar (built into Windows 10/11 & some Linux/macOS setups) supports .rar
        cmds.append(["tar", "-xf", str(archive), "-C", str(out_dir)])

    last_err = ""
    for cmd in cmds:
        try:
            proc = subprocess.run(cmd, capture_output=True, text=True, timeout=60)
            if proc.returncode == 0 and any(out_dir.iterdir()):
                return
            last_err = (proc.stderr or proc.stdout or f"exit {proc.returncode}").strip()
        except Exception as exc:
            last_err = str(exc)

    raise RuntimeError(
        f"RAR extraction requires 7z, unrar, or tar with libarchive support ({last_err or 'no extractor found'})"
    )


def _archive_stem(path: Path) -> str:
    name = path.name
    low = name.lower()
    for suf in (".tar.gz", ".tar.bz2", ".tar.xz", ".tar.zst", ".tgz", ".tbz2", ".txz", ".zip", ".rar", ".tar"):
        if low.endswith(suf):
            return name[: -len(suf)] or "app"
    return path.stem or "app"


def _is_tar_archive(path: Path) -> bool:
    low = path.name.lower()
    return low.endswith((".tar.gz", ".tgz", ".tar.bz2", ".tbz2", ".tar.xz", ".txz", ".tar"))


def install_app_from_source(
    source_path: str | Path,
    category: Literal["tuishi", "external"],
    target_os: str | None = None,
    custom_name: str = "",
) -> tuple[bool, Path | None, str]:
    """Install an app folder, archive (.zip/.rar/.tar.*), or binary file into tuishi-apps/ or apps/<os>/."""
    raw = str(source_path).strip().strip('"').strip("'")
    if not raw:
        return False, None, "Empty source path"

    src = Path(raw).expanduser()
    if not src.exists():
        return False, None, f"Path not found: {src}"

    if category == "tuishi":
        base_dir = TUISHI_APPS_DIR
    else:
        os_folder = (target_os or detect_os()).strip().lower()
        base_dir = APPS_DIR / os_folder
    base_dir.mkdir(parents=True, exist_ok=True)

    clean_custom = custom_name.strip().replace("/", "_").replace("\\", "_")

    try:
        if src.is_dir():
            dest = base_dir / (clean_custom or src.name)
            if dest.exists():
                return False, None, f"Target already exists: {dest.name}"
            shutil.copytree(src, dest)
            _ensure_posix_executables(dest)
            if category == "external":
                snapshot_factory_defaults()
            return True, dest, dest.name

        low = src.name.lower()
        if low.endswith(".zip") or low.endswith(".rar") or _is_tar_archive(src):
            with tempfile.TemporaryDirectory(prefix="tuishi_inst_") as tmp:
                tmp_dir = Path(tmp)
                if low.endswith(".zip"):
                    _safe_extract_zip(src, tmp_dir)
                elif _is_tar_archive(src):
                    _safe_extract_tar(src, tmp_dir)
                else:
                    _extract_rar(src, tmp_dir)

                entries = list(tmp_dir.iterdir())
                if len(entries) == 1 and entries[0].is_dir():
                    extracted_root = entries[0]
                    folder_name = clean_custom or extracted_root.name
                    dest = base_dir / folder_name
                    if dest.exists():
                        return False, None, f"Target already exists: {dest.name}"
                    shutil.move(str(extracted_root), str(dest))
                else:
                    folder_name = clean_custom or _archive_stem(src)
                    dest = base_dir / folder_name
                    if dest.exists():
                        return False, None, f"Target already exists: {dest.name}"
                    dest.mkdir(parents=True, exist_ok=True)
                    for item in entries:
                        shutil.move(str(item), str(dest / item.name))

            _ensure_posix_executables(dest)
            if category == "external":
                snapshot_factory_defaults()
            return True, dest, dest.name

        # Single executable / script file
        folder_name = clean_custom or src.stem or src.name
        dest = base_dir / folder_name
        if dest.exists():
            return False, None, f"Target already exists: {dest.name}"
        dest.mkdir(parents=True, exist_ok=True)
        shutil.copy2(src, dest / src.name)
        _ensure_posix_executables(dest)
        if category == "external":
            snapshot_factory_defaults()
        return True, dest, dest.name
    except Exception as exc:
        return False, None, str(exc)


def remove_installed_app(app_entry: AppEntry) -> tuple[bool, str]:
    """Delete an installed app directory (and any factory backup) from tuishi-apps/ or apps/<os>/."""
    target = app_entry.directory
    if not target.exists() or not target.is_dir():
        return False, f"Directory not found: {target}"
    try:
        shutil.rmtree(target)
        if app_entry.source == "external":
            bdir = BACKUP_DIR / app_entry.os_name / app_entry.folder_name
            if bdir.exists():
                shutil.rmtree(bdir, ignore_errors=True)
        return True, app_entry.folder_name
    except Exception as exc:
        return False, str(exc)
