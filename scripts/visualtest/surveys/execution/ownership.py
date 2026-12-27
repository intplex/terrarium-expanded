"""Claim a survey controller lock and identify live process owners."""

from __future__ import annotations

import json
import os
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path

from .files import _now, _read


def _pid_alive(pid):
    if type(pid) is not int or pid <= 0:
        return True
    if os.name == "nt":
        import ctypes
        from ctypes import wintypes

        kernel = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
        kernel.OpenProcess.restype = wintypes.HANDLE
        kernel.GetExitCodeProcess.argtypes = [
            wintypes.HANDLE,
            ctypes.POINTER(wintypes.DWORD),
        ]
        kernel.GetExitCodeProcess.restype = wintypes.BOOL
        kernel.CloseHandle.argtypes = [wintypes.HANDLE]
        kernel.CloseHandle.restype = wintypes.BOOL
        handle = kernel.OpenProcess(0x1000, False, pid)
        if not handle:
            return ctypes.get_last_error() != 87
        try:
            code = wintypes.DWORD()
            return (
                not kernel.GetExitCodeProcess(handle, ctypes.byref(code))
                or code.value == 259
            )
        finally:
            kernel.CloseHandle(handle)
    try:
        os.kill(pid, 0)
        return True
    except ProcessLookupError:
        return False
    except PermissionError:
        return True


def _claim(directory, digest):
    path = directory / ".run.lock"
    for _ in range(3):
        try:
            with path.open("x", encoding="utf-8") as stream:
                json.dump(
                    {
                        "processId": os.getpid(),
                        "createdAt": _now(),
                        "planDigest": digest,
                    },
                    stream,
                )
            return path
        except FileExistsError:
            try:
                owner = _read(path)
            except (OSError, ValueError):
                raise ValueError(
                    "Survey lock is unreadable; inspect .run.lock before retrying"
                ) from None
            if _pid_alive(owner.get("processId")):
                raise ValueError(
                    "Another survey executor owns .run.lock; no second executor was started"
                )
            try:
                path.rename(directory / f".run.lock.stale-{uuid.uuid4().hex}")
            except FileNotFoundError:
                continue
    raise ValueError(
        "Survey lock changed repeatedly; retry after the other executor stops"
    )


def _booted_at():
    """Estimate this OS boot in UTC; unknown platforms fail closed on recovery."""
    try:
        if os.name == "nt":
            import ctypes

            kernel = ctypes.WinDLL("kernel32", use_last_error=True)
            kernel.GetTickCount64.argtypes = []
            kernel.GetTickCount64.restype = ctypes.c_ulonglong
            uptime = kernel.GetTickCount64() / 1000
        else:
            uptime = float(Path("/proc/uptime").read_text().split()[0])
        if not 0 < uptime < 100 * 366 * 24 * 3600:
            return None
        return datetime.now(timezone.utc) - timedelta(seconds=uptime)
    except (OSError, ValueError, IndexError, AttributeError):
        return None
