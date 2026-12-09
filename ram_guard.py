"""RamGuard: Lightweight, offline Windows RAM & process watchdog with GUI & System Tray.

Features:
- 100% offline, zero telemetry, no login, single-instance Win32 mutex.
- 3-mode First-Run Setup Wizard (Minimal / Safe, AI & Dev, Fully Custom).
- System Tray icon (pystray + Pillow) with Open, Clean RAM Now, Pause/Resume, Exit.
- Automatic merging of optional config.local.json for private local rules.
- Win32 EmptyWorkingSet memory trimming and configurable process blacklist.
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
import queue
import sys
import threading
import time
import tkinter as tk
from tkinter import messagebox, ttk
from typing import Any, Iterable, Set
import winreg

from PIL import Image, ImageDraw
import psutil
import pystray

PROCESS_QUERY_INFORMATION = 0x0400
PROCESS_SET_QUOTA = 0x0100
ERROR_ALREADY_EXISTS = 183
RUN_REG_PATH = r"Software\Microsoft\Windows\CurrentVersion\Run"
RUN_REG_NAME = "RamGuard"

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

PRESETS: dict[str, dict[str, Any]] = {
    "minimal": {
        "label": "Minimal / Safe Mode",
        "description": "82% RAM threshold. Stops heavy idle game launchers while protecting browsers, office apps, and system processes.",
        "ram_threshold_percent": 82.0,
        "min_trim_mb": 50,
        "poll_interval_seconds": 15.0,
        "blacklist_processes": [
            "Steam.exe",
            "steamwebhelper.exe",
            "EpicGamesLauncher.exe",
        ],
        "blacklist_cmdline_tokens": [],
        "protected_processes": [
            "explorer.exe",
            "dwm.exe",
            "chrome.exe",
            "msedge.exe",
            "firefox.exe",
            "WINWORD.EXE",
            "EXCEL.EXE",
            "POWERPNT.EXE",
            "python.exe",
            "pythonw.exe",
            "RamGuard.exe",
        ],
        "protected_cmdline_tokens": [],
    },
    "ai_dev": {
        "label": "AI & Dev Mode",
        "description": "75% RAM threshold. Strictly protects AI & dev tools while blocking background launchers and sync bloat.",
        "ram_threshold_percent": 75.0,
        "min_trim_mb": 40,
        "poll_interval_seconds": 15.0,
        "blacklist_processes": [
            "Steam.exe",
            "steamwebhelper.exe",
            "EpicGamesLauncher.exe",
            "OneDrive.exe",
            "GoogleDriveFS.exe",
            "Teams.exe",
            "Discord.exe",
            "Spotify.exe",
            "XboxPcApp.exe",
            "Microsoft.SharePoint.exe",
        ],
        "blacklist_cmdline_tokens": [],
        "protected_processes": [
            "Antigravity.exe",
            "agy.exe",
            "Claude.exe",
            "Code.exe",
            "Cursor.exe",
            "ollama.exe",
            "python.exe",
            "pythonw.exe",
            "WindowsTerminal.exe",
            "chrome.exe",
            "msedge.exe",
            "explorer.exe",
            "dwm.exe",
            "RamGuard.exe",
        ],
        "protected_cmdline_tokens": [],
    },
    "custom": {
        "label": "Fully Custom Mode",
        "description": "Choose your own blocked/protected apps, add custom .exe names, and tune RAM threshold & poll interval.",
        "ram_threshold_percent": 78.0,
        "min_trim_mb": 40,
        "poll_interval_seconds": 15.0,
        "blacklist_processes": [
            "Steam.exe",
            "steamwebhelper.exe",
            "OneDrive.exe",
        ],
        "blacklist_cmdline_tokens": [],
        "protected_processes": [
            "explorer.exe",
            "dwm.exe",
            "chrome.exe",
            "msedge.exe",
            "python.exe",
            "pythonw.exe",
            "RamGuard.exe",
        ],
        "protected_cmdline_tokens": [],
    },
}

COMMON_APPS: list[str] = [
    "Steam.exe",
    "steamwebhelper.exe",
    "EpicGamesLauncher.exe",
    "OneDrive.exe",
    "GoogleDriveFS.exe",
    "Teams.exe",
    "Discord.exe",
    "Spotify.exe",
    "XboxPcApp.exe",
    "Microsoft.SharePoint.exe",
    "Antigravity.exe",
    "agy.exe",
    "Claude.exe",
    "Code.exe",
    "Cursor.exe",
    "ollama.exe",
    "WindowsTerminal.exe",
    "chrome.exe",
    "msedge.exe",
    "python.exe",
]

GUIDELINES_TEXT = (
    "What RamGuard Does:\n"
    "• Runs 100% offline on your PC with zero telemetry, no account, and no cloud sync.\n"
    "• Monitors RAM usage and trims idle background memory via Windows EmptyWorkingSet.\n"
    "• Terminates only apps you explicitly choose to block in your active profile.\n\n"
    "What RamGuard Does NOT Do:\n"
    "• Never touches Windows system processes (explorer.exe, dwm.exe, svchost.exe, etc.).\n"
    "• Never reads your files, browser history, or personal data."
)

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
    """Runtime configuration loaded from config.json and optional config.local.json."""

    first_run_completed: bool = False
    profile: str = "custom"
    blacklist_processes: Set[str] = field(default_factory=set)
    blacklist_cmdline_tokens: tuple[str, ...] = ()
    protected_processes: Set[str] = field(default_factory=lambda: set(CORE_SYSTEM_PROTECTED))
    protected_cmdline_tokens: tuple[str, ...] = ()
    raw_blacklist_processes: list[str] = field(default_factory=list)
    raw_protected_processes: list[str] = field(default_factory=list)
    ram_threshold_percent: float = 78.0
    min_trim_mb: float = 40.0
    poll_interval_seconds: float = 15.0
    loaded_files: list[str] = field(default_factory=list)
    primary_config_path: Path = field(default_factory=lambda: get_base_dir() / "config.json")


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


def find_config_paths() -> tuple[Path, Path | None]:
    """Find config.json (preferring base_dir, then parent) and optional config.local.json."""
    base_dir = get_base_dir()
    search_dirs = [base_dir]
    if base_dir.parent != base_dir:
        search_dirs.append(base_dir.parent)

    primary = base_dir / "config.json"
    for d in search_dirs:
        candidate = d / "config.json"
        if candidate.is_file():
            primary = candidate
            break

    local_cfg = None
    for d in search_dirs:
        candidate = d / "config.local.json"
        if candidate.is_file():
            local_cfg = candidate
            break

    return primary, local_cfg


def load_config(explicit_path: Path | None = None) -> WatchdogConfig:
    """Load config.json and merge optional config.local.json."""
    cfg = WatchdogConfig()
    primary_path, local_path = find_config_paths()
    if explicit_path is not None:
        primary_path = explicit_path
    cfg.primary_config_path = primary_path

    files_to_load: list[Path] = []
    if primary_path.is_file():
        files_to_load.append(primary_path)
    if local_path is not None and explicit_path is None:
        files_to_load.append(local_path)

    for path in files_to_load:
        data = _read_json(path)
        if "first_run_completed" in data:
            cfg.first_run_completed = bool(data["first_run_completed"])
        if "profile" in data and str(data["profile"]).strip():
            cfg.profile = str(data["profile"]).strip()
        if path == primary_path:
            if isinstance(data.get("blacklist_processes"), list):
                cfg.raw_blacklist_processes = [str(x).strip() for x in data["blacklist_processes"] if str(x).strip()]
            if isinstance(data.get("protected_processes"), list):
                cfg.raw_protected_processes = [str(x).strip() for x in data["protected_processes"] if str(x).strip()]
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


def save_primary_config(
    path: Path,
    profile: str,
    ram_threshold_percent: float,
    min_trim_mb: float,
    poll_interval_seconds: float,
    blacklist_processes: list[str],
    protected_processes: list[str],
) -> None:
    """Save user-selected profile locally to config.json with first_run_completed=True."""
    existing: dict[str, Any] = {}
    if path.is_file():
        try:
            existing = _read_json(path)
        except Exception:
            existing = {}

    payload = {
        "first_run_completed": True,
        "profile": profile,
        "ram_threshold_percent": round(float(ram_threshold_percent), 1),
        "min_trim_mb": int(min_trim_mb),
        "poll_interval_seconds": round(float(poll_interval_seconds), 1),
        "blacklist_processes": blacklist_processes,
        "blacklist_cmdline_tokens": existing.get("blacklist_cmdline_tokens", []),
        "protected_processes": protected_processes,
        "protected_cmdline_tokens": existing.get("protected_cmdline_tokens", []),
    }
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8") as fh:
        json.dump(payload, fh, indent=2)
        fh.write("\n")


def get_startup_command() -> str:
    """Build the command string for Windows Run registry entry."""
    if getattr(sys, "frozen", False):
        return f'"{Path(sys.executable).resolve()}" --minimized'
    return f'"{Path(sys.executable).resolve()}" "{Path(__file__).resolve()}" --minimized'


def is_startup_enabled() -> bool:
    """Check if RamGuard is registered in HKCU Run."""
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_REG_PATH, 0, winreg.KEY_READ) as key:
            winreg.QueryValueEx(key, RUN_REG_NAME)
            return True
    except FileNotFoundError:
        return False
    except OSError:
        return False


def set_startup_enabled(enabled: bool) -> None:
    """Add or remove RamGuard in HKCU\\Software\\Microsoft\\Windows\\CurrentVersion\\Run."""
    with winreg.CreateKey(winreg.HKEY_CURRENT_USER, RUN_REG_PATH) as key:
        if enabled:
            winreg.SetValueEx(key, RUN_REG_NAME, 0, winreg.REG_SZ, get_startup_command())
        else:
            try:
                winreg.DeleteValue(key, RUN_REG_NAME)
            except FileNotFoundError:
                pass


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
    force_trim: bool = False,
) -> tuple[float, int, int, float]:
    """Run one watchdog cycle and return (ram_after_pct, killed, trimmed, freed_mb)."""
    mem_before = psutil.virtual_memory()
    ram_pct = mem_before.percent
    killed = 0
    trimmed = 0

    need_trim = force_trim or (ram_pct > cfg.ram_threshold_percent)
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

    mem_after = psutil.virtual_memory()
    freed_mb = round((mem_after.available - mem_before.available) / (1024 * 1024), 1)
    if killed or trimmed:
        logger.info(
            "Cleanup: RAM %.1f%% -> %.1f%% | killed=%d | trimmed=%d | freed=%.1f MB",
            ram_pct,
            mem_after.percent,
            killed,
            trimmed,
            freed_mb,
        )

    return mem_after.percent, killed, trimmed, freed_mb


class WatchdogEngine:
    """Background daemon thread running periodic RAM & blacklist checks."""

    def __init__(self, cfg: WatchdogConfig, logger: logging.Logger) -> None:
        self.cfg = cfg
        self.logger = logger
        self._lock = threading.Lock()
        self._stop_event = threading.Event()
        self._wake_event = threading.Event()
        self.paused = False
        self.last_cleanup_text = "No cleanup run yet."
        self._thread = threading.Thread(target=self._loop, daemon=True)

    def start(self) -> None:
        self._thread.start()

    def stop(self) -> None:
        self._stop_event.set()
        self._wake_event.set()

    def reload(self, new_cfg: WatchdogConfig) -> None:
        with self._lock:
            self.cfg = new_cfg
        self._wake_event.set()

    def toggle_pause(self) -> bool:
        with self._lock:
            self.paused = not self.paused
            state = self.paused
        self.logger.info("RamGuard %s by user.", "paused" if state else "resumed")
        return state

    def clean_now(self) -> str:
        with self._lock:
            cfg = self.cfg
        ram_after, killed, trimmed, freed_mb = run_watchdog_cycle(
            cfg=cfg, logger=self.logger, force_trim=True
        )
        summary = (
            f"{time.strftime('%H:%M:%S')} — RAM {ram_after:.1f}% | "
            f"Killed: {killed} | Trimmed: {trimmed} | Freed: {freed_mb:+.1f} MB"
        )
        with self._lock:
            self.last_cleanup_text = summary
        return summary

    def _loop(self) -> None:
        while not self._stop_event.is_set():
            with self._lock:
                cfg = self.cfg
                paused = self.paused
            if not paused:
                try:
                    ram_after, killed, trimmed, freed_mb = run_watchdog_cycle(
                        cfg=cfg, logger=self.logger, force_trim=False
                    )
                    if killed or trimmed:
                        summary = (
                            f"{time.strftime('%H:%M:%S')} — RAM {ram_after:.1f}% | "
                            f"Killed: {killed} | Trimmed: {trimmed} | Freed: {freed_mb:+.1f} MB"
                        )
                        with self._lock:
                            self.last_cleanup_text = summary
                except Exception as exc:
                    self.logger.exception("Watchdog cycle error: %s", exc)

            self._wake_event.wait(timeout=max(2.0, cfg.poll_interval_seconds))
            self._wake_event.clear()


def create_tray_icon_image() -> Image.Image:
    """Generate a clean 64x64 shield/gauge System Tray icon using Pillow."""
    img = Image.new("RGBA", (64, 64), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)
    draw.rounded_rectangle((4, 4, 60, 60), radius=14, fill=(22, 119, 255, 255))
    draw.polygon([(32, 12), (50, 20), (46, 40), (32, 52), (18, 40), (14, 20)], fill=(255, 255, 255, 255))
    draw.rectangle((24, 26, 40, 36), fill=(22, 119, 255, 255))
    return img


class RamGuardApp:
    """Tkinter GUI + pystray System Tray controller."""

    def __init__(
        self,
        cfg: WatchdogConfig,
        engine: WatchdogEngine,
        logger: logging.Logger,
        start_minimized: bool,
    ) -> None:
        self.cfg = cfg
        self.engine = engine
        self.logger = logger
        self.ui_queue: queue.Queue[str] = queue.Queue()
        self.tray_icon: pystray.Icon | None = None

        self.root = tk.Tk()
        self.root.title("RamGuard — Windows RAM & Process Watchdog")
        self.root.geometry("680x620")
        self.root.minsize(620, 560)
        self.root.protocol("WM_DELETE_WINDOW", self.minimize_to_tray)

        self.container = ttk.Frame(self.root, padding=16)
        self.container.pack(fill=tk.BOTH, expand=True)

        if start_minimized:
            self.root.withdraw()
        elif not self.cfg.first_run_completed:
            self.show_setup_wizard()
        else:
            self.show_dashboard()

        self._start_tray()
        self.root.after(250, self._poll_ui_queue)

    def _start_tray(self) -> None:
        def on_open(icon, item) -> None:
            self.ui_queue.put("open")

        def on_clean(icon, item) -> None:
            self.ui_queue.put("clean")

        def on_pause(icon, item) -> None:
            self.ui_queue.put("toggle_pause")

        def on_exit(icon, item) -> None:
            self.ui_queue.put("exit")

        menu = pystray.Menu(
            pystray.MenuItem("Open RamGuard", on_open, default=True),
            pystray.MenuItem("Clean RAM Now", on_clean),
            pystray.MenuItem(
                lambda item: "Resume" if self.engine.paused else "Pause",
                on_pause,
            ),
            pystray.MenuItem("Exit", on_exit),
        )
        self.tray_icon = pystray.Icon(
            "RamGuard", create_tray_icon_image(), "RamGuard", menu
        )
        threading.Thread(target=self.tray_icon.run, daemon=True).start()

    def _poll_ui_queue(self) -> None:
        while not self.ui_queue.empty():
            action = self.ui_queue.get_nowait()
            if action == "open":
                self.restore_window()
            elif action == "clean":
                self.engine.clean_now()
                if hasattr(self, "cleanup_var"):
                    self.cleanup_var.set(self.engine.last_cleanup_text)
            elif action == "toggle_pause":
                self.engine.toggle_pause()
                if hasattr(self, "status_var"):
                    self.status_var.set("Paused" if self.engine.paused else "Active")
            elif action == "exit":
                self.quit_app()
                return
        self.root.after(250, self._poll_ui_queue)

    def _clear_container(self) -> None:
        for child in self.container.winfo_children():
            child.destroy()

    def restore_window(self) -> None:
        if not self.cfg.first_run_completed:
            self.show_setup_wizard()
        else:
            self.show_dashboard()
        self.root.deiconify()
        self.root.lift()
        self.root.focus_force()

    def minimize_to_tray(self) -> None:
        self.root.withdraw()

    def quit_app(self) -> None:
        self.engine.stop()
        if self.tray_icon is not None:
            self.tray_icon.stop()
        self.root.destroy()

    def show_setup_wizard(self, initial_mode: str | None = None) -> None:
        self._clear_container()

        ttk.Label(
            self.container,
            text="Welcome to RamGuard Setup",
            font=("Segoe UI", 15, "bold"),
        ).pack(anchor=tk.W)

        guide_frame = ttk.LabelFrame(
            self.container, text="What RamGuard Does / Does Not Do", padding=10
        )
        guide_frame.pack(fill=tk.X, pady=(8, 10))
        ttk.Label(guide_frame, text=GUIDELINES_TEXT, justify=tk.LEFT).pack(anchor=tk.W)

        mode_var = tk.StringVar(value=initial_mode or (self.cfg.profile if self.cfg.profile in PRESETS else "ai_dev"))
        startup_var = tk.BooleanVar(value=is_startup_enabled() or (not self.cfg.first_run_completed))

        modes_frame = ttk.LabelFrame(self.container, text="Choose Setup Mode", padding=10)
        modes_frame.pack(fill=tk.X, pady=(0, 8))

        for key in ("minimal", "ai_dev", "custom"):
            preset = PRESETS[key]
            rb = ttk.Radiobutton(
                modes_frame,
                text=f"{preset['label']} — {preset['description']}",
                value=key,
                variable=mode_var,
            )
            rb.pack(anchor=tk.W, pady=3)

        custom_frame = ttk.LabelFrame(
            self.container, text="Custom Mode Rules & Thresholds", padding=10
        )

        # State for custom editor
        custom_block: Set[str] = set(self.cfg.raw_blacklist_processes or PRESETS["custom"]["blacklist_processes"])
        custom_protect: Set[str] = set(self.cfg.raw_protected_processes or PRESETS["custom"]["protected_processes"])
        app_states: dict[str, tk.StringVar] = {}

        thresh_var = tk.StringVar(value=str(int(self.cfg.ram_threshold_percent)))
        interval_var = tk.StringVar(value=str(int(self.cfg.poll_interval_seconds)))

        top_custom = ttk.Frame(custom_frame)
        top_custom.pack(fill=tk.X, pady=(0, 6))
        ttk.Label(top_custom, text="RAM Threshold (%):").pack(side=tk.LEFT)
        ttk.Entry(top_custom, textvariable=thresh_var, width=6).pack(side=tk.LEFT, padx=(4, 14))
        ttk.Label(top_custom, text="Poll Interval (s):").pack(side=tk.LEFT)
        ttk.Entry(top_custom, textvariable=interval_var, width=6).pack(side=tk.LEFT, padx=(4, 0))

        # Scrollable checklist of common apps
        list_canvas = tk.Canvas(custom_frame, height=130, highlightthickness=0)
        scrollbar = ttk.Scrollbar(custom_frame, orient=tk.VERTICAL, command=list_canvas.yview)
        inner_list = ttk.Frame(list_canvas)
        inner_list.bind(
            "<Configure>",
            lambda e: list_canvas.configure(scrollregion=list_canvas.bbox("all")),
        )
        list_canvas.create_window((0, 0), window=inner_list, anchor=tk.NW)
        list_canvas.configure(yscrollcommand=scrollbar.set)
        list_canvas.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
        scrollbar.pack(side=tk.RIGHT, fill=tk.Y)

        all_known_apps = list(dict.fromkeys(COMMON_APPS + sorted(custom_block | custom_protect)))

        def populate_app_rows() -> None:
            for w in inner_list.winfo_children():
                w.destroy()
            app_states.clear()
            block_lower = {x.lower() for x in custom_block}
            protect_lower = {x.lower() for x in custom_protect}
            for app in all_known_apps:
                default_state = "ignore"
                if app.lower() in block_lower:
                    default_state = "block"
                elif app.lower() in protect_lower:
                    default_state = "protect"
                sv = tk.StringVar(value=default_state)
                app_states[app] = sv
                row = ttk.Frame(inner_list)
                row.pack(fill=tk.X, pady=1)
                ttk.Label(row, text=app, width=26).pack(side=tk.LEFT)
                ttk.Radiobutton(row, text="Block", value="block", variable=sv).pack(side=tk.LEFT, padx=4)
                ttk.Radiobutton(row, text="Protect", value="protect", variable=sv).pack(side=tk.LEFT, padx=4)
                ttk.Radiobutton(row, text="Ignore", value="ignore", variable=sv).pack(side=tk.LEFT, padx=4)

        populate_app_rows()

        add_row = ttk.Frame(custom_frame)
        add_row.pack(fill=tk.X, pady=(6, 0))
        new_exe_var = tk.StringVar()
        ttk.Entry(add_row, textvariable=new_exe_var, width=24).pack(side=tk.LEFT, padx=(0, 6))

        def add_custom_exe(target_role: str) -> None:
            exe = new_exe_var.get().strip()
            if not exe:
                return
            if not exe.lower().endswith(".exe"):
                exe += ".exe"
            if exe not in all_known_apps:
                all_known_apps.append(exe)
            if target_role == "block":
                custom_block.add(exe)
                custom_protect.discard(exe)
            else:
                custom_protect.add(exe)
                custom_block.discard(exe)
            new_exe_var.set("")
            populate_app_rows()

        ttk.Button(add_row, text="+ Add Block", command=lambda: add_custom_exe("block")).pack(side=tk.LEFT, padx=2)
        ttk.Button(add_row, text="+ Add Protect", command=lambda: add_custom_exe("protect")).pack(side=tk.LEFT, padx=2)

        def on_mode_change(*_args) -> None:
            if mode_var.get() == "custom":
                custom_frame.pack(fill=tk.BOTH, expand=True, pady=(0, 8), before=bottom_bar)
            else:
                custom_frame.pack_forget()

        bottom_bar = ttk.Frame(self.container)
        bottom_bar.pack(fill=tk.X, side=tk.BOTTOM, pady=(6, 0))

        ttk.Checkbutton(
            bottom_bar,
            text="Start automatically with Windows",
            variable=startup_var,
        ).pack(side=tk.LEFT)

        def on_save() -> None:
            selected = mode_var.get()
            if selected == "custom":
                try:
                    ram_t = float(thresh_var.get())
                    poll_i = float(interval_var.get())
                    if not (30.0 <= ram_t <= 98.0) or not (2.0 <= poll_i <= 300.0):
                        raise ValueError
                except ValueError:
                    messagebox.showerror(
                        "Invalid Settings",
                        "RAM Threshold must be 30–98% and Poll Interval 2–300s.",
                    )
                    return
                bl = [app for app, sv in app_states.items() if sv.get() == "block"]
                pr = [app for app, sv in app_states.items() if sv.get() == "protect"]
                min_trim = 40
            else:
                preset = PRESETS[selected]
                ram_t = float(preset["ram_threshold_percent"])
                poll_i = float(preset["poll_interval_seconds"])
                min_trim = int(preset["min_trim_mb"])
                bl = list(preset["blacklist_processes"])
                pr = list(preset["protected_processes"])

            save_primary_config(
                path=self.cfg.primary_config_path,
                profile=selected,
                ram_threshold_percent=ram_t,
                min_trim_mb=min_trim,
                poll_interval_seconds=poll_i,
                blacklist_processes=bl,
                protected_processes=pr,
            )
            try:
                set_startup_enabled(startup_var.get())
            except OSError as exc:
                self.logger.warning("Could not update Windows Startup registry: %s", exc)

            self.cfg = load_config()
            self.engine.reload(self.cfg)
            self.logger.info("Setup saved (profile=%s, startup=%s)", selected, startup_var.get())
            self.show_dashboard()

        ttk.Button(bottom_bar, text="Save & Activate", command=on_save).pack(side=tk.RIGHT)
        if self.cfg.first_run_completed:
            ttk.Button(bottom_bar, text="Cancel", command=self.show_dashboard).pack(side=tk.RIGHT, padx=(0, 6))

        mode_var.trace_add("write", on_mode_change)
        on_mode_change()

    def show_dashboard(self) -> None:
        self._clear_container()

        ttk.Label(
            self.container,
            text="RamGuard Dashboard",
            font=("Segoe UI", 16, "bold"),
        ).pack(anchor=tk.W)

        profile_label = PRESETS.get(self.cfg.profile, {}).get("label", self.cfg.profile.title())
        self.status_var = tk.StringVar(value="Paused" if self.engine.paused else "Active")
        self.ram_var = tk.StringVar(value=f"{psutil.virtual_memory().percent:.1f}%")
        self.cleanup_var = tk.StringVar(value=self.engine.last_cleanup_text)

        info_frame = ttk.LabelFrame(self.container, text="Live System Status", padding=12)
        info_frame.pack(fill=tk.X, pady=10)

        rows = [
            ("Active Profile:", profile_label),
            ("Watchdog State:", self.status_var),
            ("Live RAM Usage:", self.ram_var),
            ("RAM Threshold:", f"{self.cfg.ram_threshold_percent:.0f}% (poll every {self.cfg.poll_interval_seconds:.0f}s)"),
            ("Protected Apps:", f"{len(self.cfg.protected_processes)} processes"),
            ("Blocked Rules:", f"{len(self.cfg.blacklist_processes) + len(self.cfg.blacklist_cmdline_tokens)} rules"),
            ("Last Cleanup:", self.cleanup_var),
        ]
        for idx, (label, val) in enumerate(rows):
            ttk.Label(info_frame, text=label, width=18).grid(row=idx, column=0, sticky=tk.W, pady=2)
            if isinstance(val, tk.StringVar):
                ttk.Label(info_frame, textvariable=val).grid(row=idx, column=1, sticky=tk.W, pady=2)
            else:
                ttk.Label(info_frame, text=val).grid(row=idx, column=1, sticky=tk.W, pady=2)

        btn_frame = ttk.Frame(self.container)
        btn_frame.pack(fill=tk.X, pady=10)

        def do_clean_now() -> None:
            summary = self.engine.clean_now()
            self.cleanup_var.set(summary)
            self.ram_var.set(f"{psutil.virtual_memory().percent:.1f}%")

        ttk.Button(btn_frame, text="Clean RAM Now", command=do_clean_now).pack(side=tk.LEFT, padx=(0, 8))
        ttk.Button(
            btn_frame,
            text="Change Profile / Setup Wizard",
            command=lambda: self.show_setup_wizard(),
        ).pack(side=tk.LEFT, padx=(0, 8))
        ttk.Button(
            btn_frame,
            text="Edit Custom Rules",
            command=lambda: self.show_setup_wizard(initial_mode="custom"),
        ).pack(side=tk.LEFT, padx=(0, 8))
        ttk.Button(btn_frame, text="Minimize to Tray", command=self.minimize_to_tray).pack(side=tk.RIGHT)

        def refresh_live_ram() -> None:
            if hasattr(self, "ram_var") and self.root.winfo_exists():
                self.ram_var.set(f"{psutil.virtual_memory().percent:.1f}%")
                self.cleanup_var.set(self.engine.last_cleanup_text)
                self.status_var.set("Paused" if self.engine.paused else "Active")
                self.root.after(2000, refresh_live_ram)

        self.root.after(2000, refresh_live_ram)

    def run(self) -> None:
        self.root.mainloop()


def parse_args(argv: Iterable[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="RamGuard Windows RAM & process watchdog")
    parser.add_argument("--config", type=Path, default=None, help="Explicit path to config.json")
    parser.add_argument("--minimized", action="store_true", help="Start directly in System Tray")
    parser.add_argument("--log-file", type=Path, default=DEFAULT_LOG_PATH, help="Log file path")
    parser.add_argument("--once", action="store_true", help="Run a single headless cycle and exit")
    return parser.parse_args(list(argv) if argv is not None else None)


def main(argv: Iterable[str] | None = None) -> int:
    args = parse_args(argv)
    logger = setup_logger(args.log_file)
    cfg = load_config(args.config)

    mutex = acquire_single_instance_mutex()
    if mutex is None:
        logger.info("Another RamGuard instance is already running; exiting.")
        return 0

    logger.info(
        "RamGuard started (configs=%s, profile=%s, minimized=%s, ram_threshold=%.1f%%, blacklist=%d, protected=%d)",
        cfg.loaded_files or ["defaults"],
        cfg.profile,
        args.minimized,
        cfg.ram_threshold_percent,
        len(cfg.blacklist_processes) + len(cfg.blacklist_cmdline_tokens),
        len(cfg.protected_processes) + len(cfg.protected_cmdline_tokens),
    )

    try:
        if args.once:
            run_watchdog_cycle(cfg=cfg, logger=logger)
            return 0

        engine = WatchdogEngine(cfg=cfg, logger=logger)
        engine.start()
        app = RamGuardApp(
            cfg=cfg,
            engine=engine,
            logger=logger,
            start_minimized=args.minimized,
        )
        app.run()
    except Exception as exc:
        logger.exception("RamGuard encountered an unexpected error: %s", exc)
        return 1
    finally:
        kernel32.CloseHandle(mutex)

    return 0


if __name__ == "__main__":
    sys.exit(main())
