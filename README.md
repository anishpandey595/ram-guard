# RAM Guard

An offline Windows GUI and system-tray memory watchdog for low-memory laptops — no account, no telemetry, and built-in protection for critical Windows system processes.

## What It Actually Solves

- **3-mode first-run setup wizard** — Choose *Minimal / Safe* (`82%`), *AI & Dev* (`75%`, protects editors, browsers, and dev tools), or *Fully Custom* per-executable block/protect lists.
- **Local config & tray controls** — Stores settings locally in `config.json` (with git-ignored `config.local.json` overrides) and supports `--minimized` startup with one-click *Clean RAM Now* and *Pause / Resume*.

## Run or Build from Source

Requires Python 3.10+ on Windows:

```powershell
git clone https://github.com/anishpandey595/ram-guard.git
cd ram-guard

python -m pip install -r requirements.txt
python ram_guard.py

# Optional standalone executable
python -m pip install pyinstaller
python -m PyInstaller --onefile --noconsole --name RamGuard ram_guard.py
```

Copy `config.json` alongside `dist\RamGuard.exe` if running the packaged binary. Prebuilt releases live under [GitHub Releases](../../releases/latest).

---

<p align="center">
  <sub>Part of <a href="https://github.com/anishpandey595">Anish Kumar Pandey's</a> workshop · Also see:
  <a href="https://github.com/anishpandey595/jimmy-website-chatbot">AskJimmy</a> ·
  <a href="https://github.com/anishpandey595/expenseflow-slm-finetune">ExpenseFlow SLM</a> ·
  <a href="https://github.com/anishpandey595/hybrid-abstention-rag">Hybrid Abstention RAG</a> ·
  <a href="https://github.com/anishpandey595/career-autopilot-jobscraper">Career Autopilot</a> ·
  <a href="https://github.com/anishpandey595/quick-shot">QuickShot</a></sub>
</p>
