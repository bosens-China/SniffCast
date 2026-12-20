"""Runtime PID/creation-time tracking, graceful stop signaling, PATH enrichment, and log tailing."""

from __future__ import annotations

import ctypes
import os
import socket
import sys
import time
from collections.abc import Callable, MutableMapping
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any, TextIO

import httpx

from backend.core.config import LOG_FILE
from backend.core.storage import BACKEND_DIR, BASE_DIR, DATA_DIR, read_json, write_json_atomic

GATEWAY_DIR = BASE_DIR
RUNTIME_FILE = DATA_DIR / "service_runtime.json"
STOP_SIGNAL_FILE = DATA_DIR / "service.stop"
STATIC_INDEX_FILE = BACKEND_DIR / "static" / "index.html"

_PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
_STILL_ACTIVE = 259


class _FileTime(ctypes.Structure):
    _fields_ = [("dwLowDateTime", ctypes.c_uint32), ("dwHighDateTime", ctypes.c_uint32)]


@dataclass(frozen=True)
class ServiceRuntimeInfo:
    pid: int
    create_time: int
    instance_id: str
    host: str
    port: int
    started_at: float
    executable: str

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, raw: dict[str, Any]) -> ServiceRuntimeInfo | None:
        try:
            pid = int(raw["pid"])
            port = int(raw["port"])
            instance_id = str(raw["instance_id"]).strip()
            if pid <= 0 or port <= 0 or not instance_id:
                return None
            return cls(
                pid=pid,
                create_time=int(raw.get("create_time", 0)),
                instance_id=instance_id,
                host=str(raw.get("host") or "0.0.0.0"),
                port=port,
                started_at=float(raw.get("started_at", 0.0)),
                executable=str(raw.get("executable") or ""),
            )
        except (KeyError, TypeError, ValueError):
            return None


def _query_win32_process(pid: int) -> tuple[bool, int]:
    """Return `(is_running, creation_filetime)` using Win32 kernel32 handles."""
    if pid <= 0:
        return False, 0
    windll = getattr(ctypes, "windll", None)
    if windll is None:
        return False, 0

    kernel32 = windll.kernel32
    open_proc = kernel32.OpenProcess
    open_proc.argtypes = [ctypes.c_uint32, ctypes.c_int, ctypes.c_uint32]
    open_proc.restype = ctypes.c_void_p

    handle = open_proc(_PROCESS_QUERY_LIMITED_INFORMATION, 0, pid)
    if not handle:
        return False, 0

    close_handle = kernel32.CloseHandle
    close_handle.argtypes = [ctypes.c_void_p]
    close_handle.restype = ctypes.c_int

    try:
        get_exit = kernel32.GetExitCodeProcess
        get_exit.argtypes = [ctypes.c_void_p, ctypes.POINTER(ctypes.c_uint32)]
        get_exit.restype = ctypes.c_int
        exit_code = ctypes.c_uint32(0)
        if not get_exit(handle, ctypes.byref(exit_code)) or exit_code.value != _STILL_ACTIVE:
            return False, 0

        get_times = kernel32.GetProcessTimes
        ft_ptr = ctypes.POINTER(_FileTime)
        get_times.argtypes = [ctypes.c_void_p, ft_ptr, ft_ptr, ft_ptr, ft_ptr]
        get_times.restype = ctypes.c_int
        creation = _FileTime()
        exit_t = _FileTime()
        kernel_t = _FileTime()
        user_t = _FileTime()
        if not get_times(
            handle,
            ctypes.byref(creation),
            ctypes.byref(exit_t),
            ctypes.byref(kernel_t),
            ctypes.byref(user_t),
        ):
            return True, 0
        filetime = (int(creation.dwHighDateTime) << 32) | int(creation.dwLowDateTime)
        return True, filetime
    finally:
        close_handle(handle)


def get_process_create_time(pid: int) -> int:
    """Return the OS process creation timestamp (Win32 FILETIME, or 0 on non-Windows)."""
    if sys.platform == "win32":
        alive, created = _query_win32_process(pid)
        return created if alive else 0
    return 0


def is_process_alive(pid: int, expected_create_time: int = 0) -> bool:
    """Check if `pid` is alive and matches `expected_create_time` (immune to PID reuse)."""
    if pid <= 0:
        return False
    if sys.platform == "win32":
        alive, actual_create_time = _query_win32_process(pid)
        if not alive:
            return False
        if expected_create_time > 0 and actual_create_time > 0 and actual_create_time != expected_create_time:
            return False
        return True
    try:
        os.kill(pid, 0)
        return True
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    except OSError:
        return False


def read_runtime_info(runtime_file: Path = RUNTIME_FILE) -> ServiceRuntimeInfo | None:
    raw = read_json(runtime_file, None)
    if not isinstance(raw, dict):
        return None
    return ServiceRuntimeInfo.from_dict(raw)


def write_runtime_info(info: ServiceRuntimeInfo, runtime_file: Path = RUNTIME_FILE) -> None:
    write_json_atomic(runtime_file, info.to_dict())


def remove_runtime_files(
    instance_id: str | None = None,
    *,
    runtime_file: Path = RUNTIME_FILE,
    stop_file: Path = STOP_SIGNAL_FILE,
) -> None:
    """Clean up runtime metadata (if matching `instance_id` or unconditional) and stop flag."""
    if instance_id is not None:
        current = read_runtime_info(runtime_file)
        if current is not None and current.instance_id != instance_id:
            return
    try:
        runtime_file.unlink(missing_ok=True)
    except OSError:
        pass
    try:
        stop_file.unlink(missing_ok=True)
    except OSError:
        pass


def get_active_service_runtime(
    *,
    runtime_file: Path = RUNTIME_FILE,
    stop_file: Path = STOP_SIGNAL_FILE,
    alive_fn: Callable[[int, int], bool] = is_process_alive,
) -> ServiceRuntimeInfo | None:
    """Return active daemon metadata, cleaning up stale files if the process is gone."""
    info = read_runtime_info(runtime_file)
    if info is None:
        return None
    if alive_fn(info.pid, info.create_time):
        return info
    remove_runtime_files(info.instance_id, runtime_file=runtime_file, stop_file=stop_file)
    return None


def request_graceful_stop(instance_id: str, *, stop_file: Path = STOP_SIGNAL_FILE) -> None:
    stop_file.parent.mkdir(parents=True, exist_ok=True)
    tmp = stop_file.with_suffix(".stop.tmp")
    tmp.write_text(instance_id.strip() or "*", encoding="utf-8")
    os.replace(tmp, stop_file)


def clear_stop_signal(*, stop_file: Path = STOP_SIGNAL_FILE) -> None:
    try:
        stop_file.unlink(missing_ok=True)
    except OSError:
        pass


def should_stop_instance(instance_id: str, *, stop_file: Path = STOP_SIGNAL_FILE) -> bool:
    if not stop_file.is_file():
        return False
    try:
        token = stop_file.read_text(encoding="utf-8", errors="replace").strip()
    except OSError:
        return False
    return token in ("*", instance_id)


def enrich_windows_user_path(
    env: MutableMapping[str, str] | None = None,
    *,
    gateway_dir: Path = GATEWAY_DIR,
) -> list[str]:
    """Append user-level tool folders (fnm, WinGet, .local/bin, Volta, nvm) missed by non-shell logon."""
    target_env: MutableMapping[str, str] = os.environ if env is None else env
    candidates: list[Path] = [gateway_dir / ".venv" / "Scripts"]

    appdata = target_env.get("APPDATA", "")
    localappdata = target_env.get("LOCALAPPDATA", "")
    userprofile = target_env.get("USERPROFILE", "")
    fnm_dir = target_env.get("FNM_DIR", "")
    nvm_symlink = target_env.get("NVM_SYMLINK", "")

    if fnm_dir:
        candidates.append(Path(fnm_dir) / "aliases" / "default")
    if appdata:
        candidates.append(Path(appdata) / "fnm" / "aliases" / "default")
    if localappdata:
        candidates.extend(
            [
                Path(localappdata) / "fnm" / "aliases" / "default",
                Path(localappdata) / "Microsoft" / "WinGet" / "Links",
                Path(localappdata) / "Volta" / "bin",
            ]
        )
    if nvm_symlink:
        candidates.append(Path(nvm_symlink))
    if userprofile:
        candidates.append(Path(userprofile) / ".local" / "bin")

    raw_path = target_env.get("PATH") or target_env.get("Path") or ""
    parts = [p for p in raw_path.split(os.pathsep) if p.strip()]
    normalized_existing = {os.path.normcase(os.path.normpath(p)) for p in parts}

    added: list[str] = []
    for candidate in candidates:
        if not candidate.is_dir():
            continue
        cand_str = str(candidate)
        norm = os.path.normcase(os.path.normpath(cand_str))
        if norm not in normalized_existing:
            parts.append(cand_str)
            normalized_existing.add(norm)
            added.append(cand_str)

    if added:
        target_env["PATH"] = os.pathsep.join(parts)
    return added


def is_tcp_port_open(port: int, *, host: str = "127.0.0.1", timeout: float = 0.3) -> bool:
    try:
        with socket.create_connection((host, port), timeout=timeout):
            return True
    except OSError:
        return False


def probe_local_health(port: int, *, timeout: float = 1.5) -> dict[str, Any] | None:
    """Query `http://127.0.0.1:<port>/api/health` bypassing any system HTTP proxy."""
    url = f"http://127.0.0.1:{port}/api/health"
    try:
        with httpx.Client(timeout=timeout, trust_env=False) as client:
            resp = client.get(url)
            if resp.status_code == 200:
                payload = resp.json()
                if isinstance(payload, dict) and payload.get("ok") is True:
                    return payload
    except Exception:
        return None
    return None


def tail_log_lines(log_file: Path = LOG_FILE, *, lines: int = 80) -> list[str]:
    if lines <= 0 or not log_file.is_file():
        return []
    try:
        content = log_file.read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError:
        return []
    return content[-lines:]


def follow_log_file(
    log_file: Path = LOG_FILE,
    *,
    initial_lines: int = 80,
    out: TextIO | None = None,
    poll_interval: float = 0.4,
    stop_check: Callable[[], bool] | None = None,
) -> None:
    """Print the last `initial_lines` lines and stream appended log output (rotation-safe)."""
    stream = sys.stdout if out is None else out
    for line in tail_log_lines(log_file, lines=initial_lines):
        stream.write(f"{line}\n")
    stream.flush()

    offset = log_file.stat().st_size if log_file.is_file() else 0
    while True:
        if stop_check is not None and stop_check():
            return
        time.sleep(poll_interval)
        if not log_file.is_file():
            offset = 0
            continue
        try:
            current_size = log_file.stat().st_size
            if current_size < offset:
                offset = 0
            if current_size > offset:
                with log_file.open("r", encoding="utf-8", errors="replace") as fh:
                    fh.seek(offset)
                    chunk = fh.read()
                    offset = fh.tell()
                if chunk:
                    stream.write(chunk)
                    if not chunk.endswith("\n"):
                        stream.write("\n")
                    stream.flush()
        except OSError:
            continue
