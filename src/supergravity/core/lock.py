"""Cross-platform single-job file lock with stale PID recovery."""
from __future__ import annotations

import contextlib
import ctypes
import os
import platform
from collections.abc import Iterator
from pathlib import Path


def _pid_alive(pid: int) -> bool:
    if pid <= 0:
        return False
    if platform.system() == "Windows":
        PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
        SYNCHRONIZE = 0x00100000
        handle = ctypes.windll.kernel32.OpenProcess(
            PROCESS_QUERY_LIMITED_INFORMATION | SYNCHRONIZE, False, pid
        )
        if not handle:
            return False
        try:
            STILL_ACTIVE = 259
            exit_code = ctypes.c_ulong(0)
            if ctypes.windll.kernel32.GetExitCodeProcess(handle, ctypes.byref(exit_code)):
                return exit_code.value == STILL_ACTIVE
            return True
        finally:
            ctypes.windll.kernel32.CloseHandle(handle)
    try:
        os.kill(pid, 0)
        return True
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    except OSError:
        return False


@contextlib.contextmanager
def acquire_job_lock(lock_file: Path, label: str = "Supergravity") -> Iterator[None]:
    """Acquire an exclusive PID lock file to prevent concurrent browser credit races."""
    lock_file.parent.mkdir(parents=True, exist_ok=True)
    for _ in range(2):
        try:
            fd = os.open(str(lock_file), os.O_CREAT | os.O_EXCL | os.O_RDWR)
            try:
                os.write(fd, str(os.getpid()).encode("ascii"))
            finally:
                os.close(fd)
            break
        except FileExistsError:
            try:
                raw = lock_file.read_text(encoding="utf-8", errors="ignore").strip()
                existing_pid = int(raw) if raw.isdigit() else 0
            except OSError:
                existing_pid = 0
            if existing_pid and _pid_alive(existing_pid):
                raise RuntimeError(
                    f"Another {label} job is already active (PID {existing_pid}, lock={lock_file})."
                ) from None
            with contextlib.suppress(OSError):
                lock_file.unlink()
    else:
        raise RuntimeError(f"Could not acquire lock file {lock_file}.")

    try:
        yield
    finally:
        with contextlib.suppress(OSError):
            lock_file.unlink()
