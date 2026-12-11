"""Windows ConPTY (CreatePseudoConsole) wrapper using pure-Python ctypes."""

from __future__ import annotations

import ctypes
import ctypes.wintypes as wt
import os
import subprocess
from pathlib import Path

_IS_WINDOWS = os.name == "nt"

if _IS_WINDOWS:
    _kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)

    class _COORD(ctypes.Structure):
        _fields_ = [("X", ctypes.c_short), ("Y", ctypes.c_short)]

    class _STARTUPINFOEXW(ctypes.Structure):
        _fields_ = [
            ("cb", wt.DWORD),
            ("lpReserved", wt.LPWSTR),
            ("lpDesktop", wt.LPWSTR),
            ("lpTitle", wt.LPWSTR),
            ("dwX", wt.DWORD),
            ("dwY", wt.DWORD),
            ("dwXSize", wt.DWORD),
            ("dwYSize", wt.DWORD),
            ("dwXCountChars", wt.DWORD),
            ("dwYCountChars", wt.DWORD),
            ("dwFillAttribute", wt.DWORD),
            ("dwFlags", wt.DWORD),
            ("wShowWindow", wt.WORD),
            ("cbReserved2", wt.WORD),
            ("lpReserved2", ctypes.c_void_p),
            ("hStdInput", wt.HANDLE),
            ("hStdOutput", wt.HANDLE),
            ("hStdError", wt.HANDLE),
            ("lpAttributeList", ctypes.c_void_p),
        ]

    class _PROCESS_INFORMATION(ctypes.Structure):
        _fields_ = [
            ("hProcess", wt.HANDLE),
            ("hThread", wt.HANDLE),
            ("dwProcessId", wt.DWORD),
            ("dwThreadId", wt.DWORD),
        ]

    _HPCON = ctypes.c_void_p
    _PROC_THREAD_ATTRIBUTE_PSEUDOCONSOLE = 0x00020016
    _EXTENDED_STARTUPINFO_PRESENT = 0x00080000
    _CREATE_UNICODE_ENVIRONMENT = 0x00000400
    _STARTF_USESTDHANDLES = 0x00000100
    _STILL_ACTIVE = 259


def _build_win_env_block(env: dict[str, str]) -> ctypes.Array:
    """Encode an environment dict as a double-null-terminated UTF-16LE block."""
    items = [f"{k}={v}" for k, v in sorted(env.items()) if "=" not in k and "\x00" not in k and "\x00" not in v]
    block = "\x00".join(items) + "\x00\x00"
    return ctypes.create_unicode_buffer(block)


class ConPTYProcess:
    """Manages a Windows child process attached to a native PseudoConsole (ConPTY)."""

    def __init__(
        self,
        command: list[str],
        *,
        cwd: str | Path,
        env: dict[str, str],
        cols: int = 100,
        rows: int = 30,
    ) -> None:
        if not _IS_WINDOWS:
            raise OSError("ConPTY is only supported on Windows.")

        self._closed = False
        self._hpc = _HPCON()
        self._h_in_w = wt.HANDLE()
        self._h_out_r = wt.HANDLE()
        self._attr_buf = None
        self._pi = _PROCESS_INFORMATION()

        h_in_r, h_out_w = wt.HANDLE(), wt.HANDLE()
        if not _kernel32.CreatePipe(ctypes.byref(h_in_r), ctypes.byref(self._h_in_w), None, 0):
            raise ctypes.WinError(ctypes.get_last_error())
        if not _kernel32.CreatePipe(ctypes.byref(self._h_out_r), ctypes.byref(h_out_w), None, 0):
            _kernel32.CloseHandle(h_in_r)
            _kernel32.CloseHandle(self._h_in_w)
            raise ctypes.WinError(ctypes.get_last_error())

        hr = _kernel32.CreatePseudoConsole(
            _COORD(max(20, cols), max(8, rows)),
            h_in_r,
            h_out_w,
            0,
            ctypes.byref(self._hpc),
        )
        _kernel32.CloseHandle(h_in_r)
        _kernel32.CloseHandle(h_out_w)
        if hr != 0:
            _kernel32.CloseHandle(self._h_in_w)
            _kernel32.CloseHandle(self._h_out_r)
            raise OSError(f"CreatePseudoConsole failed with HRESULT 0x{hr & 0xFFFFFFFF:08x}")

        attr_size = ctypes.c_size_t(0)
        _kernel32.InitializeProcThreadAttributeList(None, 1, 0, ctypes.byref(attr_size))
        self._attr_buf = ctypes.create_string_buffer(attr_size.value)
        if not _kernel32.InitializeProcThreadAttributeList(self._attr_buf, 1, 0, ctypes.byref(attr_size)):
            self._cleanup_handles()
            raise ctypes.WinError(ctypes.get_last_error())

        if not _kernel32.UpdateProcThreadAttribute(
            self._attr_buf,
            0,
            _PROC_THREAD_ATTRIBUTE_PSEUDOCONSOLE,
            self._hpc,
            ctypes.sizeof(_HPCON),
            None,
            None,
        ):
            self._cleanup_handles()
            raise ctypes.WinError(ctypes.get_last_error())

        si = _STARTUPINFOEXW()
        si.cb = ctypes.sizeof(_STARTUPINFOEXW)
        si.dwFlags = _STARTF_USESTDHANDLES
        si.hStdInput = None
        si.hStdOutput = None
        si.hStdError = None
        si.lpAttributeList = ctypes.cast(self._attr_buf, ctypes.c_void_p)

        cmdline = subprocess.list2cmdline(command)
        env_buf = _build_win_env_block(env)
        flags = _EXTENDED_STARTUPINFO_PRESENT | _CREATE_UNICODE_ENVIRONMENT

        ok = _kernel32.CreateProcessW(
            None,
            cmdline,
            None,
            None,
            False,
            flags,
            ctypes.cast(env_buf, ctypes.c_void_p),
            str(cwd),
            ctypes.byref(si),
            ctypes.byref(self._pi),
        )
        if not ok:
            err = ctypes.get_last_error()
            self._cleanup_handles()
            raise ctypes.WinError(err)

    @property
    def pid(self) -> int:
        return int(self._pi.dwProcessId)

    def read(self, max_bytes: int = 4096) -> bytes:
        """Read available bytes from the ConPTY output pipe; returns b'' on EOF."""
        if self._closed:
            return b""
        buf = ctypes.create_string_buffer(max_bytes)
        read_n = wt.DWORD(0)
        ok = _kernel32.ReadFile(self._h_out_r, buf, max_bytes, ctypes.byref(read_n), None)
        if not ok or read_n.value == 0:
            return b""
        return buf.raw[: read_n.value]

    def write(self, data: bytes) -> bool:
        """Write input bytes into the ConPTY input pipe."""
        if self._closed or not data:
            return False
        written = wt.DWORD(0)
        ok = _kernel32.WriteFile(self._h_in_w, data, len(data), ctypes.byref(written), None)
        return bool(ok)

    def resize(self, cols: int, rows: int) -> None:
        if self._closed or not self._hpc:
            return
        _kernel32.ResizePseudoConsole(self._hpc, _COORD(max(20, cols), max(8, rows)))

    def poll(self) -> int | None:
        if not self._pi.hProcess:
            return 0
        ec = wt.DWORD(0)
        if _kernel32.GetExitCodeProcess(self._pi.hProcess, ctypes.byref(ec)):
            if ec.value == _STILL_ACTIVE:
                return None
            return int(ec.value)
        return None

    def wait(self, timeout_sec: float | None = None) -> int:
        if not self._pi.hProcess:
            return 0
        ms = 0xFFFFFFFF if timeout_sec is None else max(0, int(timeout_sec * 1000))
        _kernel32.WaitForSingleObject(self._pi.hProcess, ms)
        rc = self.poll()
        return 0 if rc is None else rc

    def terminate(self, wait_timeout: float = 1.5) -> None:
        if self._pi.hProcess and self.poll() is None:
            # ClosePseudoConsole first signals attached console apps cleanly; fallback to TerminateProcess
            if self._hpc:
                _kernel32.ClosePseudoConsole(self._hpc)
                self._hpc = _HPCON()
            if self.poll() is None:
                _kernel32.WaitForSingleObject(self._pi.hProcess, int(wait_timeout * 1000))
            if self.poll() is None:
                _kernel32.TerminateProcess(self._pi.hProcess, 1)
                _kernel32.WaitForSingleObject(self._pi.hProcess, 1000)

    def close(self) -> None:
        if self._closed:
            return
        self._closed = True
        self._cleanup_handles()

    def _cleanup_handles(self) -> None:
        if self._hpc:
            _kernel32.ClosePseudoConsole(self._hpc)
            self._hpc = _HPCON()
        if self._attr_buf is not None:
            _kernel32.DeleteProcThreadAttributeList(self._attr_buf)
            self._attr_buf = None
        for h_attr in ("_h_in_w", "_h_out_r"):
            h = getattr(self, h_attr, None)
            if h:
                _kernel32.CloseHandle(h)
                setattr(self, h_attr, wt.HANDLE())
        if self._pi.hThread:
            _kernel32.CloseHandle(self._pi.hThread)
            self._pi.hThread = wt.HANDLE()
        if self._pi.hProcess:
            _kernel32.CloseHandle(self._pi.hProcess)
            self._pi.hProcess = wt.HANDLE()
