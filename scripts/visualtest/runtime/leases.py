"""Persistent byte-range locks shared by Python controllers and Java workers."""

from __future__ import annotations

import errno
import os
import stat
import threading
from pathlib import Path
from typing import BinaryIO

from visualtest.runtime.files import filesystem_path

_registry_lock = threading.RLock()
_registry: set[tuple[int, Path]] = set()


class LeaseBusy(ValueError):
    """Another controller or worker holds the requested lease."""


def _lock(stream: BinaryIO, acquire: bool):
    stream.seek(0)
    if os.name == "nt":
        import msvcrt

        mode = msvcrt.LK_NBLCK if acquire else msvcrt.LK_UNLCK
        msvcrt.locking(stream.fileno(), mode, 1)
    else:
        import fcntl

        mode = fcntl.LOCK_EX | fcntl.LOCK_NB if acquire else fcntl.LOCK_UN
        fcntl.lockf(stream.fileno(), mode, 1)


class FileLease:
    """Hold byte zero until close or process exit; never replace the lock file."""

    def __init__(self, path: Path, *, create: bool = True):
        self.path = Path(os.path.abspath(path))
        self.create = create
        self._stream: BinaryIO | None = None
        self._key = os.getpid(), self.path

    def acquire(self):
        with _registry_lock:
            # POSIX record locks belong to the process: opening and closing a
            # second descriptor can release its first lock. Check before open.
            if self._stream is not None or self._key in _registry:
                raise LeaseBusy(f"Lease already held: {self.path}")
            if self.path.parent.resolve(strict=True) != self.path.parent:
                raise ValueError("Lease directory must not be redirected")
            path = filesystem_path(self.path)
            if path.is_symlink() or (
                path.exists() and getattr(path.lstat(), "st_file_attributes", 0) & 0x400
            ):
                raise ValueError("Lease file must not be redirected")
            flags = (
                os.O_RDWR | getattr(os, "O_BINARY", 0) | getattr(os, "O_NOFOLLOW", 0)
            )
            if self.create:
                flags |= os.O_CREAT
            descriptor = os.open(path, flags, 0o600)
            stream = os.fdopen(descriptor, "r+b", buffering=0)
            try:
                attributes = os.fstat(stream.fileno())
                if not stat.S_ISREG(attributes.st_mode) or attributes.st_nlink > 1:
                    raise ValueError(
                        "Lease must be an ordinary file without hard links"
                    )
                try:
                    _lock(stream, True)
                except OSError as error:
                    if error.errno in (errno.EACCES, errno.EAGAIN, errno.EDEADLK):
                        raise LeaseBusy(
                            f"Lease held by another process: {self.path}"
                        ) from error
                    raise
            except BaseException:
                stream.close()
                raise
            self._stream = stream
            _registry.add(self._key)
        return self

    def close(self):
        with _registry_lock:
            stream, self._stream = self._stream, None
            if stream is None:
                return
            try:
                _lock(stream, False)
            finally:
                stream.close()
                _registry.discard(self._key)

    def __enter__(self):
        return self.acquire()

    def __exit__(self, *_):
        self.close()


def held(path: Path) -> bool:
    """Probe the Java-compatible lock; a leftover unlocked file is available."""
    lease = FileLease(path, create=False)
    try:
        lease.acquire()
    except FileNotFoundError:
        return False
    except LeaseBusy:
        return True
    else:
        lease.close()
        return False
