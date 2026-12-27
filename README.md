<picture>
  <source media="(prefers-color-scheme: dark)" srcset="./assets/header-dark.svg" />
  <source media="(prefers-color-scheme: light)" srcset="./assets/header-light.svg" />
  <img alt="RAM Guard" src="./assets/header-light.svg" width="100%" />
</picture>

An offline Windows GUI and system-tray RAM watchdog built for low-memory laptops. No login, zero telemetry, and strict protection for Windows system processes and your active dev tools.

## What It Does

- **3-Mode First-Run Setup Wizard** — Pick *Minimal / Safe* (`82%` threshold, trims idle game launchers), *AI & Dev* (`75%`, protects editors, terminals, browsers, and local AI runtimes), or *Fully Custom* per-executable rules.
- **Local Config Only** — Saves preferences in `config.json` (with git-ignored `config.local.json` overrides) and supports `--minimized` startup with tray actions for *Clean RAM Now* and *Pause / Resume*.

## Quickstart

Download `RamGuard-v1.0.0-Windows.zip` from [GitHub Releases](../../releases/latest), or run/build from source on Python 3.10+:

```powershell
git clone https://github.com/anishpandey595/ram-guard.git
cd ram-guard

python -m pip install -r requirements.txt
python ram_guard.py
```

Optional standalone binary:

```powershell
python -m pip install pyinstaller
python -m PyInstaller --onefile --noconsole --name RamGuard ram_guard.py
```

## Tradeoffs & Current Limits

- **Windows-only** (`Win32` tray integration and Windows `.exe` process names).
- **Unsigned standalone build:** Windows SmartScreen may prompt once on the prebuilt `.exe`; running `python ram_guard.py` avoids SmartScreen completely.

---

<p align="center">
  <sub>Built by <a href="https://github.com/anishpandey595">Anish Kumar Pandey</a> ·
  <a href="https://github.com/anishpandey595/jimmy-website-chatbot">AskJimmy</a> ·
  <a href="https://github.com/anishpandey595/mia-desktop">Mia Desktop</a> ·
  <a href="https://github.com/anishpandey595/hybrid-abstention-rag">Hybrid Abstention RAG</a> ·
  <a href="https://github.com/anishpandey595/expenseflow-slm-finetune">ExpenseFlow SLM</a> ·
  <a href="https://github.com/anishpandey595/career-autopilot-jobscraper">Career Autopilot</a> ·
  <a href="https://github.com/anishpandey595/quick-shot">QuickShot</a></sub>
</p>
