"""Lightweight, configurable Windows background RAM & process watchdog.

Designed for low-memory Windows 10/11 systems:
- Enforces single-instance execution via a Win32 named mutex.
- Loads rules and thresholds from config.json (plus optional config.local.json).
- Polls system RAM and running processes at a configurable interval.
- Auto-kills blacklisted processes/command-line tokens if they respawn.
- Strictly protects Windows system processes and configured apps.
- Trims idle working-set memory via Win32 EmptyWorkingSet when RAM exceeds threshold.
"""

from __future__ import annotations

import argparse
import ctypes
from ctypes import wintypes
from dataclasses import dataclass, field
import json
import logging
from logging.handlers import RotatingFileHandler
import os
from pathlib import Path
import sys
import time
from typing import Any, Iterable, Set

import psutil

PROCESS_QUERY_INFORMATION = 0x0400
PROCESS_SET_QUOTA = 0x0100
ERROR_ALREADY_EXISTS = 183

CORE_SYSTEM_PROTECTED: Set[str] = {
    "system",
    "system idle process",
    "registry",
    "smss.exe",
    "csrss.exe",
    "wininit.exe",
    "services.exe",
    "lsass.exe",
    "svchost.exe",
    "winlogon.exe",
    "dwm.exe",
    "explorer.exe",
    "audiodg.exe",
    "fontdrvhost.exe",
    "sihost.exe",
    "taskhostw.exe",
    "ctfmon.exe",
    "ramguard.exe",
    "ram_guard.exe",
}

kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
psapi = ctypes.WinDLL("psapi", use_last_error=True)

kernel32.CreateMutexW.argtypes = [wintypes.LPVOID, wintypes.BOOL, wintypes.LPCWSTR]
kernel32.CreateMutexW.restype = wintypes.HANDLE
kernel32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
kernel32.OpenProcess.restype = wintypes.HANDLE
kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
kernel32.CloseHandle.restype = wintypes.BOOL
psapi.EmptyWorkingSet.argtypes = [wintypes.HANDLE]
psapi.EmptyWorkingSet.restype = wintypes.BOOL


def get_base_dir() -> Path:
    """Resolve the directory of the running executable or Python script."""
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parent


DEFAULT_LOG_PATH = get_base_dir() / "ram_guard.log"


@dataclass
class WatchdogConfig:
    """Runtime configuration loaded from config.json and config.local.json."""

    blacklist_processes: Set[str] = field(default_factory=set)
    blacklist_cmdline_tokens: tuple[str, ...] = ()
    protected_processes: Set[str] = field(default_factory=lambda: set(CORE_SYSTEM_PROTECTED))
    protected_cmdline_tokens: tuple[str, ...] = ()
    ram_threshold_percent: float = 78.0
    min_trim_mb: float = 40.0
    poll_interval_seconds: float = 15.0
    loaded_files: list[str] = field(default_factory=list)


def _read_json(path: Path) -> dict[str, Any]:
    with path.open("r", encoding="utf-8") as fh:
        data = json.load(fh)
    return data if isinstance(data, dict) else {}


def _merge_lower_set(base: Set[str], extra: Any) -> Set[str]:
    if not isinstance(extra, list):
        return base
    return base | {str(item).strip().lower() for item in extra if str(item).strip()}


def _merge_lower_tokens(base: tuple[str, ...], extra: Any) -> tuple[str, ...]:
    if not isinstance(extra, list):
        return base
    seen = list(base)
    for item in extra:
        tok = str(item).strip().lower()
        if tok and tok not in seen:
            seen.append(tok)
    return tuple(seen)


def load_config(explicit_path: Path | None = None) -> WatchdogConfig:
    """Load config.json and merge config.local.json from exe dir or its parent."""
    cfg = WatchdogConfig()
    base_dir = get_base_dir()
    search_dirs = [base_dir]
    if base_dir.parent != base_dir:
        search_dirs.append(base_dir.parent)

    files_to_load: list[Path] = []
    if explicit_path is not None:
        if explicit_path.is_file():
            files_to_load.append(explicit_path)
    else:
        for d in search_dirs:
            candidate = d / "config.json"
            if candidate.is_file():
                files_to_load.append(candidate)
                break
        for d in search_dirs:
            local_candidate = d / "config.local.json"
            if local_candidate.is_file():
                files_to_load.append(local_candidate)
                break

    for path in files_to_load:
        data = _read_json(path)
        cfg.blacklist_processes = _merge_lower_set(
            cfg.blacklist_processes, data.get("blacklist_processes")
        )
        cfg.blacklist_cmdline_tokens = _merge_lower_tokens(
            cfg.blacklist_cmdline_tokens, data.get("blacklist_cmdline_tokens")
        )
        cfg.protected_processes = _merge_lower_set(
            cfg.protected_processes, data.get("protected_processes")
        )
        cfg.protected_cmdline_tokens = _merge_lower_tokens(
            cfg.protected_cmdline_tokens, data.get("protected_cmdline_tokens")
        )
        if "ram_threshold_percent" in data:
            cfg.ram_threshold_percent = float(data["ram_threshold_percent"])
        if "min_trim_mb" in data:
            cfg.min_trim_mb = float(data["min_trim_mb"])
        if "poll_interval_seconds" in data:
            cfg.poll_interval_seconds = float(data["poll_interval_seconds"])
        cfg.loaded_files.append(str(path))

    return cfg


def setup_logger(log_path: Path) -> logging.Logger:
    """Configure a small rotating log file with no console output."""
    log_path.parent.mkdir(parents=True, exist_ok=True)
    logger = logging.getLogger("ram_guard")
    logger.setLevel(logging.INFO)
    logger.handlers.clear()

    handler = RotatingFileHandler(
        log_path, maxBytes=256 * 1024, backupCount=2, encoding="utf-8"
    )
    handler.setFormatter(
        logging.Formatter("%(asctime)s [%(levelname)s] %(message)s")
    )
    logger.addHandler(handler)
    return logger


def acquire_single_instance_mutex(name: str = "Local\\RamGuardMutex") -> int | None:
    """Acquire a named Win32 mutex. Returns handle if acquired, else None."""
    handle = kernel32.CreateMutexW(None, False, name)
    if not handle:
        return None
    if ctypes.get_last_error() == ERROR_ALREADY_EXISTS:
        kernel32.CloseHandle(handle)
        return None
    return handle


def is_protected(name_lower: str, cmdline_lower: str, cfg: WatchdogConfig) -> bool:
    """Return True if process is protected by name or command-line token."""
    if not name_lower or name_lower in cfg.protected_processes:
        return True
    return any(token in cmdline_lower for token in cfg.protected_cmdline_tokens)


def is_blacklisted(name_lower: str, cmdline_lower: str, cfg: WatchdogConfig) -> bool:
    """Return True if process matches the blacklist and is not protected."""
    if is_protected(name_lower, cmdline_lower, cfg):
        return False
    if name_lower in cfg.blacklist_processes:
        return True
    return any(token in cmdline_lower for token in cfg.blacklist_cmdline_tokens)


def trim_working_set(pid: int) -> bool:
    """Ask Windows to page out idle pages for a process via EmptyWorkingSet."""
    handle = kernel32.OpenProcess(
        PROCESS_QUERY_INFORMATION | PROCESS_SET_QUOTA, False, pid
    )
    if not handle:
        return False
    try:
        return bool(psapi.EmptyWorkingSet(handle))
    finally:
        kernel32.CloseHandle(handle)


def run_watchdog_cycle(
    cfg: WatchdogConfig,
    logger: logging.Logger,
) -> tuple[float, int, int]:
    """Run one watchdog cycle: auto-kill blacklisted apps and trim RAM if > threshold."""
    mem_before = psutil.virtual_memory()
    ram_pct = mem_before.percent
    killed = 0
    trimmed = 0

    need_trim = ram_pct > cfg.ram_threshold_percent
    min_trim_bytes = int(cfg.min_trim_mb * 1024 * 1024)
    current_pid = os.getpid()

    for proc in psutil.process_iter(["pid", "name", "memory_info", "cmdline"]):
        pid = proc.info.get("pid")
        if not pid or pid == current_pid or pid <= 4:
            continue

        name_lower = (proc.info.get("name") or "").lower()
        cmdline_lower = " ".join(proc.info.get("cmdline") or []).lower()

        if is_protected(name_lower, cmdline_lower, cfg):
            continue

        if is_blacklisted(name_lower, cmdline_lower, cfg):
            try:
                proc.kill()
                killed += 1
                logger.info("Auto-killed blacklisted process: %s (PID %d)", name_lower, pid)
            except (psutil.NoSuchProcess, psutil.AccessDenied):
                pass
            continue

        if need_trim:
            mem_info = proc.info.get("memory_info")
            if mem_info and mem_info.rss >= min_trim_bytes:
                if trim_working_set(pid):
                    trimmed += 1

    if killed or trimmed:
        mem_after = psutil.virtual_memory()
        freed_mb = round((mem_after.available - mem_before.available) / (1024 * 1024), 1)
        logger.info(
            "Cleanup: RAM %.1f%% -> %.1f%% | killed=%d | trimmed=%d | freed=%.1f MB",
            ram_pct,
            mem_after.percent,
            killed,
            trimmed,
            freed_mb,
        )

    return ram_pct, killed, trimmed


def parse_args(argv: Iterable[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Silent Windows RAM & process watchdog")
    parser.add_argument("--config", type=Path, default=None, help="Explicit path to config.json")
    parser.add_argument("--interval", type=float, default=None, help="Override polling interval (s)")
    parser.add_argument("--ram-threshold", type=float, default=None, help="Override RAM %% trigger")
    parser.add_argument("--min-trim-mb", type=float, default=None, help="Override minimum RSS (MB)")
    parser.add_argument("--log-file", type=Path, default=DEFAULT_LOG_PATH, help="Log file path")
    parser.add_argument("--once", action="store_true", help="Run a single cycle and exit")
    return parser.parse_args(list(argv) if argv is not None else None)


def main(argv: Iterable[str] | None = None) -> int:
    args = parse_args(argv)
    logger = setup_logger(args.log_file)
    cfg = load_config(args.config)

    if args.interval is not None:
        cfg.poll_interval_seconds = args.interval
    if args.ram_threshold is not None:
        cfg.ram_threshold_percent = args.ram_threshold
    if args.min_trim_mb is not None:
        cfg.min_trim_mb = args.min_trim_mb

    mutex = acquire_single_instance_mutex()
    if mutex is None:
        logger.info("Another RamGuard instance is already running; exiting.")
        return 0

    logger.info(
        "RamGuard started (configs=%s, interval=%.1fs, ram_threshold=%.1f%%, min_trim_mb=%.0f, blacklist=%d, protected=%d)",
        cfg.loaded_files or ["defaults"],
        cfg.poll_interval_seconds,
        cfg.ram_threshold_percent,
        cfg.min_trim_mb,
        len(cfg.blacklist_processes) + len(cfg.blacklist_cmdline_tokens),
        len(cfg.protected_processes) + len(cfg.protected_cmdline_tokens),
    )

    try:
        while True:
            run_watchdog_cycle(cfg=cfg, logger=logger)
            if args.once:
                break
            time.sleep(max(2.0, cfg.poll_interval_seconds))
    except KeyboardInterrupt:
        logger.info("RamGuard stopped by KeyboardInterrupt.")
    except Exception as exc:
        logger.exception("RamGuard encountered an unexpected error: %s", exc)
        return 1
    finally:
        kernel32.CloseHandle(mutex)

    return 0


if __name__ == "__main__":
    sys.exit(main())
