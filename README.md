# RamGuard

A lightweight, 100% offline Windows GUI & System Tray RAM watchdog for low-memory laptops. No login, zero telemetry, and built-in protection for Windows system processes.

## Download (Windows)

Download the latest standalone release from [GitHub Releases](../../releases/latest):

1. Extract `RamGuard-v1.0.0-Windows.zip` into a folder of your choice.
2. Run `RamGuard.exe`.
   > **Note on Windows SmartScreen:** Because this is an unsigned open-source `.exe`, Windows Defender SmartScreen may show *"Windows protected your PC"*. Click **More info** -> **Run anyway** to launch.
3. On first launch, choose your profile in the **Setup Wizard** and click **Save & Activate**.

## 3-Mode First-Run Setup Wizard

- **Mode 1 — Minimal / Safe Mode (`82%` threshold):** Stops heavy idle game launchers (`Steam.exe`, `steamwebhelper.exe`, `EpicGamesLauncher.exe`) while protecting browsers, office suites, and Windows system processes.
- **Mode 2 — AI & Dev Mode (`75%` threshold):** Strictly protects AI & developer tools (`Antigravity.exe`, `agy.exe`, `Claude.exe`, `Code.exe`, `Cursor.exe`, `ollama.exe`, `python.exe`, `WindowsTerminal.exe`, `chrome.exe`, `msedge.exe`) while blocking background launchers and sync bloat.
- **Mode 3 — Fully Custom Mode:** Interactive checklist of common apps to block or protect, add/remove custom `.exe` rules, and custom RAM threshold % and poll interval.

## Offline Local Configuration

- Your chosen profile is saved **locally** to `config.json` on your device (`"first_run_completed": true`)—nothing is ever sent over the network.
- You can optionally create a `config.local.json` file alongside `config.json` (ignored by git) to layer private rules on top of the defaults.
- **System Tray Controls:** Minimize to the System Tray at any time, or launch with `--minimized` (used automatically when *"Start automatically with Windows"* is enabled). Right-click the tray icon for **Open RamGuard**, **Clean RAM Now**, **Pause / Resume**, and **Exit**.

## Build from Source

Requires Python 3.10+ on Windows:

```powershell
python -m pip install -r requirements.txt pyinstaller
python -m PyInstaller --onefile --noconsole --name RamGuard ram_guard.py
```

Copy `config.json` into `dist/` alongside `RamGuard.exe`, or keep it in the parent directory.
