"""Subprocess & ConPTY/PTY execution engine with PATH and XDG/AppData isolation."""

from __future__ import annotations

import codecs
import os
import re
import subprocess
import threading
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable

from .conpty import ConPTYProcess
from .discovery import AppEntry
from .vt_screen import VTScreenBuffer

_IS_WINDOWS = os.name == "nt"

_OSC_RE = re.compile(r"\x1b\][^\x07\x1b]*(?:\x07|\x1b\\)")
_NON_SGR_CSI_RE = re.compile(r"\x1b\[[\x30-\x3f]*[\x20-\x2f]*[A-LN-Za-ln-z@`~]")
_SINGLE_ESC_RE = re.compile(r"\x1b[=>()][A-Za-z0-9]?")

KEY_SEQUENCE_MAP: dict[str, bytes] = {
    "enter": b"\r",
    "tab": b"\t",
    "shift+tab": b"\x1b[Z",
    "backspace": b"\x7f",
    "escape": b"\x1b",
    "up": b"\x1b[A",
    "down": b"\x1b[B",
    "right": b"\x1b[C",
    "left": b"\x1b[D",
    "home": b"\x1b[H",
    "end": b"\x1b[F",
    "delete": b"\x1b[3~",
    "insert": b"\x1b[2~",
    "pageup": b"\x1b[5~",
    "pagedown": b"\x1b[6~",
    "ctrl+c": b"\x03",
    "ctrl+d": b"\x04",
    "ctrl+z": b"\x1a",
    "space": b" ",
}


@dataclass
class ProcessEvent:
    """Event emitted from a running subprocess or ConPTY session to the UI."""

    kind: str  # "started" | "output" | "vt_frame" | "exited" | "error"
    text: str = ""
    rich_text: Any = None
    returncode: int | None = None


def build_app_env(app: AppEntry, lang: str = "en") -> tuple[dict[str, str], dict[str, str]]:
    """Build an isolated environment with app PATH, XDG_CONFIG_HOME, and XDG_STATE_HOME."""
    env = os.environ.copy()
    env["TUISHI_LANG"] = lang if lang in ("tr", "en") else "en"
    if app.kind == "shell":
        # Interactive shells keep normal user home/APPDATA/XDG paths and start in user's directory.
        env.setdefault("PYTHONUNBUFFERED", "1")
        env.setdefault("PYTHONIOENCODING", "utf-8")
        env["TERM"] = "xterm-256color"
        env["COLORTERM"] = "truecolor"
        env["FORCE_COLOR"] = "1"
        env["CLICOLOR"] = "1"
        return env, {
            "PATH_PREFIX": "",
            "XDG_CONFIG_HOME": env.get("XDG_CONFIG_HOME", ""),
            "XDG_STATE_HOME": env.get("XDG_STATE_HOME", ""),
        }
    app_dir = app.directory.resolve()

    path_candidates: list[Path] = []
    if app.executable is not None:
        path_candidates.append(app.executable.resolve().parent)
    path_candidates.append(app_dir)
    bin_dir = app_dir / "bin"
    if bin_dir.is_dir():
        path_candidates.append(bin_dir)

    seen: set[str] = set()
    prepended: list[str] = []
    # Include per-app downloaded dependency bin dirs (.deps/bin + .tuishi_deps.json)
    deps_bin = app_dir / ".deps" / "bin"
    if deps_bin.is_dir():
        path_candidates.insert(0, deps_bin)
    deps_manifest = app_dir / ".tuishi_deps.json"
    extra_py_paths: list[str] = []
    deps_py = app_dir / ".deps" / "py"
    if deps_py.is_dir():
        extra_py_paths.append(str(deps_py))
    if deps_manifest.is_file():
        try:
            import json
            meta = json.loads(deps_manifest.read_text(encoding="utf-8"))
            for ep in meta.get("extra_paths", []):
                p = Path(ep)
                if p.is_dir():
                    path_candidates.insert(0, p)
            for pp in meta.get("python_paths", []):
                p = Path(pp)
                if p.is_dir() and str(p) not in extra_py_paths:
                    extra_py_paths.append(str(p))
        except (OSError, ValueError):
            pass

    for p in path_candidates:
        s = str(p)
        key = os.path.normcase(s)
        if p.exists() and key not in seen:
            seen.add(key)
            prepended.append(s)

    existing_path = env.get("PATH", "")
    env["PATH"] = os.pathsep.join([*prepended, existing_path]) if existing_path else os.pathsep.join(prepended)
    if extra_py_paths:
        cur_py = env.get("PYTHONPATH", "")
        env["PYTHONPATH"] = os.pathsep.join([*extra_py_paths, cur_py]) if cur_py else os.pathsep.join(extra_py_paths)

    xdg_root = app_dir
    xdg_config = xdg_root / ".config"
    xdg_state = xdg_root / ".state"
    xdg_data = xdg_root / ".data"
    xdg_cache = xdg_root / ".cache"
    for d in (xdg_config, xdg_state, xdg_data, xdg_cache):
        d.mkdir(parents=True, exist_ok=True)

    env["XDG_CONFIG_HOME"] = str(xdg_config)
    env["XDG_STATE_HOME"] = str(xdg_state)
    env["XDG_DATA_HOME"] = str(xdg_data)
    env["XDG_CACHE_HOME"] = str(xdg_cache)
    # On Windows, isolate Roaming/Local AppData inside the app folder for external apps
    if _IS_WINDOWS and app.source == "os":
        env["APPDATA"] = str(xdg_config)
        env["LOCALAPPDATA"] = str(xdg_state)

    env.setdefault("PYTHONUNBUFFERED", "1")
    env.setdefault("PYTHONIOENCODING", "utf-8")
    env["TERM"] = "xterm-256color"
    env["COLORTERM"] = "truecolor"
    env["FORCE_COLOR"] = "1"
    env["CLICOLOR"] = "1"

    summary = {
        "PATH_PREFIX": os.pathsep.join(prepended),
        "XDG_CONFIG_HOME": str(xdg_config),
        "XDG_STATE_HOME": str(xdg_state),
    }
    return env, summary


def sanitize_ansi_for_richlog(chunk: str) -> str:
    """Strip cursor-positioning/OSC sequences while preserving SGR colors for RichLog."""
    cleaned = _OSC_RE.sub("", chunk)
    cleaned = _NON_SGR_CSI_RE.sub("", cleaned)
    cleaned = _SINGLE_ESC_RE.sub("", cleaned)
    cleaned = cleaned.replace("\r\n", "\n")
    return cleaned


class SubprocessManager:
    """Manages an embedded ConPTY/PTY (or piped fallback) child process."""

    def __init__(self, on_event: Callable[[ProcessEvent], None]) -> None:
        self._on_event = on_event
        self._pty_proc: ConPTYProcess | None = None
        self._pipe_proc: subprocess.Popen[bytes] | None = None
        self._posix_master_fd: int | None = None
        self._current_app: AppEntry | None = None
        self._lock = threading.Lock()
        self._vt_lock = threading.RLock()
        self._reader_thread: threading.Thread | None = None
        self._vt = VTScreenBuffer(cols=100, rows=28)
        self._cols = 100
        self._rows = 28

    @property
    def is_running(self) -> bool:
        with self._lock:
            if self._pty_proc is not None:
                return self._pty_proc.poll() is None
            if self._pipe_proc is not None:
                return self._pipe_proc.poll() is None
            return False

    @property
    def current_app(self) -> AppEntry | None:
        return self._current_app

    def resize(self, cols: int, rows: int) -> None:
        cols = max(20, cols)
        rows = max(8, rows)
        with self._vt_lock:
            if cols == self._cols and rows == self._rows:
                return
            self._cols = cols
            self._rows = rows
            self._vt.resize(self._cols, self._rows)
            if self._vt.uses_cursor_addressing or self._vt.is_alt_screen:
                snapshot = self._vt.render_rich_text()
            else:
                snapshot = None
        with self._lock:
            if self._pty_proc is not None:
                self._pty_proc.resize(self._cols, self._rows)
            elif self._posix_master_fd is not None and not _IS_WINDOWS:
                try:
                    import fcntl
                    import struct
                    import termios

                    winsize = struct.pack("HHHH", self._rows, self._cols, 0, 0)
                    fcntl.ioctl(self._posix_master_fd, termios.TIOCSWINSZ, winsize)
                except OSError:
                    pass
        if snapshot is not None:
            self._on_event(ProcessEvent("vt_frame", rich_text=snapshot))

    def start(self, app: AppEntry, cols: int = 100, rows: int = 28, lang: str = "en") -> dict[str, str] | None:
        """Start an AppEntry inside a real PseudoConsole/PTY (or piped fallback)."""
        if not app.is_launchable:
            self._on_event(ProcessEvent("error", f"No executable found for '{app.name}'."))
            return None

        self.stop(wait_timeout=1.5)
        self._cols = max(20, cols)
        self._rows = max(8, rows)
        with self._vt_lock:
            self._vt = VTScreenBuffer(cols=self._cols, rows=self._rows)
            if app.kind == "shell":
                self._vt.uses_cursor_addressing = True
        self._current_app = app

        env, env_summary = build_app_env(app, lang=lang)
        cwd = str(app.directory if app.kind == "shell" else (app.executable.parent if app.executable else app.directory))

        # 1. Windows ConPTY (gives TUI apps a real terminal handle inside our RichLog/VT pane!)
        if _IS_WINDOWS:
            try:
                pty_proc = ConPTYProcess(
                    app.command,
                    cwd=cwd,
                    env=env,
                    cols=self._cols,
                    rows=self._rows,
                )
                with self._lock:
                    self._pty_proc = pty_proc
                self._on_event(ProcessEvent("started", f"{app.name} (ConPTY PID: {pty_proc.pid})"))
                self._reader_thread = threading.Thread(
                    target=self._read_conpty_loop,
                    args=(pty_proc,),
                    daemon=True,
                    name=f"tuishi-conpty-{pty_proc.pid}",
                )
                self._reader_thread.start()
                return env_summary
            except Exception:
                # Fall through to piped Popen fallback if ConPTY isn't available
                pass
        else:
            # POSIX pty support for Linux / macOS
            try:
                import pty

                master_fd, slave_fd = pty.openpty()
                proc = subprocess.Popen(
                    app.command,
                    cwd=cwd,
                    env=env,
                    stdin=slave_fd,
                    stdout=slave_fd,
                    stderr=slave_fd,
                    start_new_session=True,
                    close_fds=True,
                )
                os.close(slave_fd)
                with self._lock:
                    self._pipe_proc = proc
                    self._posix_master_fd = master_fd
                self.resize(self._cols, self._rows)
                self._on_event(ProcessEvent("started", f"{app.name} (PTY PID: {proc.pid})"))
                self._reader_thread = threading.Thread(
                    target=self._read_posix_pty_loop,
                    args=(proc, master_fd),
                    daemon=True,
                    name=f"tuishi-pty-{proc.pid}",
                )
                self._reader_thread.start()
                return env_summary
            except Exception:
                pass

        # 2. Standard piped subprocess fallback
        try:
            proc = subprocess.Popen(
                app.command,
                cwd=cwd,
                env=env,
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                bufsize=0,
            )
        except OSError as exc:
            self._on_event(ProcessEvent("error", f"Start error: {exc}"))
            self._current_app = None
            return None

        with self._lock:
            self._pipe_proc = proc

        self._on_event(ProcessEvent("started", f"{app.name} (PID: {proc.pid})"))
        self._reader_thread = threading.Thread(
            target=self._read_pipe_loop,
            args=(proc,),
            daemon=True,
            name=f"tuishi-proc-{proc.pid}",
        )
        self._reader_thread.start()
        return env_summary

    def _emit_stream_chunk(self, decoded: str, line_state: dict[str, Any]) -> None:
        """Route decoded output either to live 2D VT frame or line-buffered RichLog."""
        with self._vt_lock:
            self._vt.feed(decoded)
            is_vt = self._vt.uses_cursor_addressing or self._vt.is_alt_screen
            if is_vt:
                now = time.monotonic()
                timer = line_state.get("frame_timer")
                if now - line_state["last_frame_at"] >= 0.045:
                    if timer is not None:
                        timer.cancel()
                        line_state["frame_timer"] = None
                    line_state["last_frame_at"] = now
                    snapshot = self._vt.render_rich_text()
                else:
                    snapshot = None
                    if timer is None and not line_state.get("closed"):
                        def _flush_vt() -> None:
                            with self._vt_lock:
                                if line_state.get("closed"):
                                    return
                                line_state["frame_timer"] = None
                                line_state["last_frame_at"] = time.monotonic()
                                frame = self._vt.render_rich_text()
                            self._on_event(ProcessEvent("vt_frame", rich_text=frame))

                        t = threading.Timer(0.048, _flush_vt)
                        t.daemon = True
                        line_state["frame_timer"] = t
                        t.start()
            else:
                snapshot = None

        if is_vt:
            if snapshot is not None:
                self._on_event(ProcessEvent("vt_frame", rich_text=snapshot))
            return

        # Line-oriented mode for CLI/REPL tools
        pending = line_state["pending"] + decoded
        normalized = pending.replace("\r\n", "\n")
        if "\n" in normalized:
            parts = normalized.split("\n")
            lines = parts[:-1]
            line_state["pending"] = parts[-1]
            for line in lines:
                cleaned = sanitize_ansi_for_richlog(line)
                for seg in cleaned.split("\r"):
                    if seg or "\r" not in cleaned:
                        self._on_event(ProcessEvent("output", seg))
        else:
            line_state["pending"] = normalized
            # Flush prompt-like partial lines shortly if no newline follows
            clean_part = sanitize_ansi_for_richlog(normalized)
            if clean_part.strip():
                self._on_event(ProcessEvent("output", clean_part))
                line_state["pending"] = ""

    def _read_conpty_loop(self, proc: ConPTYProcess) -> None:
        decoder = codecs.getincrementaldecoder("utf-8")(errors="replace")
        state: dict[str, Any] = {"pending": "", "last_frame_at": 0.0}

        while True:
            raw = proc.read(4096)
            if not raw:
                break
            decoded = decoder.decode(raw, final=False)
            if decoded:
                self._emit_stream_chunk(decoded, state)

        tail = decoder.decode(b"", final=True)
        if tail:
            self._emit_stream_chunk(tail, state)
        with self._vt_lock:
            state["closed"] = True
            timer = state.get("frame_timer")
            if timer is not None:
                timer.cancel()
                state["frame_timer"] = None
        if state["pending"]:
            cleaned = sanitize_ansi_for_richlog(state["pending"])
            if cleaned.strip():
                self._on_event(ProcessEvent("output", cleaned))

        rc = proc.wait(timeout_sec=2.0)
        with self._lock:
            if self._pty_proc is proc:
                self._pty_proc = None
        proc.close()
        self._on_event(ProcessEvent("exited", returncode=rc))

    def _read_posix_pty_loop(self, proc: subprocess.Popen[bytes], master_fd: int) -> None:
        decoder = codecs.getincrementaldecoder("utf-8")(errors="replace")
        state: dict[str, Any] = {"pending": "", "last_frame_at": 0.0}
        while True:
            try:
                raw = os.read(master_fd, 4096)
            except OSError:
                break
            if not raw:
                break
            decoded = decoder.decode(raw, final=False)
            if decoded:
                self._emit_stream_chunk(decoded, state)
        try:
            os.close(master_fd)
        except OSError:
            pass
        rc = proc.wait()
        with self._lock:
            if self._pipe_proc is proc:
                self._pipe_proc = None
                self._posix_master_fd = None
        self._on_event(ProcessEvent("exited", returncode=rc))

    def _read_pipe_loop(self, proc: subprocess.Popen[bytes]) -> None:
        decoder = codecs.getincrementaldecoder("utf-8")(errors="replace")
        state: dict[str, Any] = {"pending": "", "last_frame_at": 0.0}
        stdout = proc.stdout
        if stdout is not None:
            while True:
                try:
                    raw = stdout.read(4096)
                except OSError:
                    break
                if not raw:
                    break
                decoded = decoder.decode(raw, final=False)
                if decoded:
                    self._emit_stream_chunk(decoded, state)
        tail = decoder.decode(b"", final=True)
        if tail:
            self._emit_stream_chunk(tail, state)
        rc = proc.wait()
        with self._lock:
            if self._pipe_proc is proc:
                self._pipe_proc = None
        self._on_event(ProcessEvent("exited", returncode=rc))

    def send_line(self, text: str) -> bool:
        """Write a line + enter to the running process stdin/PTY."""
        ending = "\r" if (self._pty_proc is not None or self._posix_master_fd is not None) else "\n"
        return self.send_raw((text + ending).encode("utf-8"))

    def send_raw(self, data: str | bytes) -> bool:
        """Write raw bytes to the running ConPTY, PTY, or pipe stdin."""
        payload = data.encode("utf-8") if isinstance(data, str) else data
        with self._lock:
            if self._pty_proc is not None:
                return self._pty_proc.write(payload)
            if self._posix_master_fd is not None:
                try:
                    os.write(self._posix_master_fd, payload)
                    return True
                except OSError:
                    return False
            proc = self._pipe_proc
            if proc is None or proc.poll() is not None or proc.stdin is None:
                return False
            try:
                proc.stdin.write(payload)
                proc.stdin.flush()
                return True
            except OSError:
                return False

    @property
    def mouse_enabled(self) -> bool:
        return self._vt.mouse_tracking

    @property
    def mouse_any_event(self) -> bool:
        return self._vt.mouse_any_event

    def send_mouse_event(
        self,
        button: int,
        col_1based: int,
        row_1based: int,
        *,
        pressed: bool = True,
        motion: bool = False,
        scroll_delta: int = 0,
        shift: bool = False,
        alt: bool = False,
        ctrl: bool = False,
    ) -> bool:
        """Encode and forward an SGR mouse event to ConPTY/PTY."""
        if not self._vt.mouse_tracking and scroll_delta == 0:
            return False
        x = max(1, min(self._cols, col_1based))
        y = max(1, min(self._rows, row_1based))
        mod_bits = (4 if shift else 0) + (8 if alt else 0) + (16 if ctrl else 0)
        if scroll_delta < 0:
            code = 64 + mod_bits
            suffix = "M"
        elif scroll_delta > 0:
            code = 65 + mod_bits
            suffix = "M"
        else:
            # button=3 means no button held during hover motion (code 35)
            code = max(0, button) + mod_bits + (32 if motion else 0)
            suffix = "M" if pressed else "m"

        seq = f"\x1b[<{code};{x};{y}{suffix}".encode("ascii")
        return self.send_raw(seq)

    def send_key_name(self, key: str) -> bool:
        """Translate a Textual key name into VT/ANSI bytes and forward to stdin/PTY."""
        low = key.lower()
        if low in KEY_SEQUENCE_MAP:
            return self.send_raw(KEY_SEQUENCE_MAP[low])
        if low.startswith("ctrl+") and len(low) == 6 and "a" <= low[5] <= "z":
            ctrl_byte = ord(low[5]) - ord("a") + 1
            return self.send_raw(bytes([ctrl_byte]))
        if len(key) == 1:
            return self.send_raw(key.encode("utf-8"))
        return False

    def send_eof(self) -> bool:
        """Send Ctrl+D (or close pipe stdin) to signal EOF."""
        with self._lock:
            if self._pty_proc is not None:
                return self._pty_proc.write(b"\x04")
            if self._posix_master_fd is not None:
                try:
                    os.write(self._posix_master_fd, b"\x04")
                    return True
                except OSError:
                    return False
            proc = self._pipe_proc
            if proc is None or proc.poll() is not None or proc.stdin is None:
                return False
            try:
                proc.stdin.close()
                return True
            except OSError:
                return False

    def stop(self, wait_timeout: float = 2.0) -> None:
        """Terminate any active ConPTY or piped process cleanly."""
        with self._lock:
            pty_proc = self._pty_proc
            pipe_proc = self._pipe_proc
        if pty_proc is not None:
            pty_proc.terminate(wait_timeout=wait_timeout)
            pty_proc.close()
            with self._lock:
                if self._pty_proc is pty_proc:
                    self._pty_proc = None
        if pipe_proc is not None:
            if pipe_proc.poll() is None:
                try:
                    pipe_proc.terminate()
                    pipe_proc.wait(timeout=wait_timeout)
                except subprocess.TimeoutExpired:
                    try:
                        pipe_proc.kill()
                        pipe_proc.wait(timeout=1.0)
                    except OSError:
                        pass
                except OSError:
                    pass
            with self._lock:
                if self._pipe_proc is pipe_proc:
                    self._pipe_proc = None
                    self._posix_master_fd = None
