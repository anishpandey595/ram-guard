# RamGuard

A lightweight, configurable Windows background RAM and process watchdog for low-memory laptops. Compiled into a silent, windowless standalone executable (`RamGuard.exe`), it prevents background bloat and memory thrashing without slowing down active work.

## Features

- **Low-Overhead Polling**: Checks system memory and running processes on a configurable interval (default `15s`) with minimal CPU usage and single-instance Win32 mutex enforcement.
- **Configurable Auto-Kill Blacklist**: Terminates unwanted background processes by executable name or command-line token if they respawn.
- **RAM Threshold Guard**: When overall system RAM usage exceeds the configured threshold (default `78%`), trims idle working-set memory from non-protected background processes via the Windows `EmptyWorkingSet` API (`psapi.dll`) and logs timestamped cleanup stats (`ram_guard.log`).
- **Silent Windowless Execution**: Runs completely in the background with no console window when built with PyInstaller `--noconsole`.

## Safety Guards

RamGuard protects critical Windows processes and user-configured applications from both termination and working-set trimming:

- **Built-in Core System Protection**: `System`, `Registry`, `smss.exe`, `csrss.exe`, `wininit.exe`, `services.exe`, `lsass.exe`, `svchost.exe`, `winlogon.exe`, `dwm.exe`, `explorer.exe`, `audiodg.exe`, `fontdrvhost.exe`, `sihost.exe`, `taskhostw.exe`, `ctfmon.exe`, and `RamGuard.exe`.
- **User-Protected Lists**: Any process name in `protected_processes` or command-line match in `protected_cmdline_tokens` always takes precedence over blacklist rules.

## Configuration (`config.json` & `config.local.json`)

RamGuard automatically searches for `config.json` in the running executable/script directory and its parent directory, then merges `config.local.json` (git-ignored) if present so you can keep personal rules private.

Example `config.json`:

```json
{
  "ram_threshold_percent": 78.0,
  "min_trim_mb": 40,
  "poll_interval_seconds": 15.0,
  "blacklist_processes": [
    "Steam.exe",
    "steamwebhelper.exe",
    "OneDrive.exe"
  ],
  "blacklist_cmdline_tokens": [],
  "protected_processes": [
    "explorer.exe",
    "dwm.exe",
    "chrome.exe",
    "python.exe",
    "pythonw.exe",
    "RamGuard.exe"
  ],
  "protected_cmdline_tokens": []
}
```

### CLI Overrides

```powershell
python ram_guard.py --once
python ram_guard.py --ram-threshold 80 --interval 20
```

## Build Standalone `.exe`

Requires Python 3.10+ on Windows:

```powershell
python -m pip install -r requirements.txt
python -m pip install pyinstaller
python -m PyInstaller --onefile --noconsole --name RamGuard ram_guard.py
```

Copy `config.json` (and optional `config.local.json`) into `dist/` alongside `RamGuard.exe`, or keep them in the parent project directory.

## Manage Background Execution

```powershell
# Launch silently
Start-Process .\dist\RamGuard.exe -WindowStyle Hidden

# Stop running instance
Stop-Process -Name RamGuard -Force

# Add to Windows Startup (Current User)
Set-ItemProperty -Path "HKCU:\Software\Microsoft\Windows\CurrentVersion\Run" -Name "RamGuard" -Value "`"$PWD\dist\RamGuard.exe`""

# Remove from Windows Startup
Remove-ItemProperty -Path "HKCU:\Software\Microsoft\Windows\CurrentVersion\Run" -Name "RamGuard"
```
