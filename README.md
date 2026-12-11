<div align="center">

# 🛡️ Automated Local Backup & Versioning Daemon

### 100% Offline Windows Continuous Local Backup, SHA-256 Differential Vault & Point-in-Time Versioning Studio

[![Platform](https://img.shields.io/badge/Platform-Windows%2010%20%7C%2011-0078D6?style=for-the-badge&logo=windows&logoColor=white)](https://github.com/aniket296/local-backup-versioning-daemon)
[![Python](https://img.shields.io/badge/Python-3.11%2B-3776AB?style=for-the-badge&logo=python&logoColor=white)](https://www.python.org/)
[![Vault Engine](https://img.shields.io/badge/Vault-SHA--256%20Differential-D4A853?style=for-the-badge)](#architecture--vault-layout)
[![Cloud Cost](https://img.shields.io/badge/Cloud%20Cost-Zero%20%28100%25%20Offline%29-10B981?style=for-the-badge)](#why-this-exists)
[![Packaging](https://img.shields.io/badge/Dist-PyInstaller%20%2B%20Inno%20Setup-38BDF8?style=for-the-badge)](#quickstart-guide)
[![License: MIT](https://img.shields.io/badge/License-MIT-9CA3AF?style=for-the-badge)](pyproject.toml)

</div>

---

## Why This Exists

Developers, writers, students, and researchers routinely lose hours of work to accidental `Shift+Delete`, bad overwrites, broken refactors, or silent disk corruption—often in folders that aren't committed to Git or synced to a paid cloud service.

**Automated Local Backup & Versioning Daemon** turns any local drive, external SSD, or secondary partition into an enterprise-grade, **100% offline point-in-time versioning vault** with zero recurring cloud storage fees:

- **Zero Redundant Copies:** Every file payload is hashed with `SHA-256`, compressed (`zlib` or `lzma`), and stored once in a content-addressed blob vault. Unchanged files across dozens of snapshots reference the exact same compressed blob.
- **Zero-Effort Protection:** A debounced `watchdog` daemon monitors your working directories in real time, coalescing bursts of rapid editor saves into clean point-in-time snapshots while minimizing quietly to the Windows system tray.
- **Instant Recovery & Diffing:** Browse any historical snapshot like a file explorer, inspect color-coded unified text diffs between any two versions, and restore either a single accidentally deleted file or an entire folder in one click.

---

## Key Features

- **SHA-256 Content-Addressed Differential Compression (`zlib` / `lzma`):** Deduplicates unchanged and identical files across snapshots, prefixing each compressed payload with a 4-byte codec magic header (`ZLB1` / `LZM1`) and writing files atomically (`*.part -> os.replace`).
- **Rolling Retention & Mark-and-Sweep Blob Garbage Collection:** Enforces per-job limits on both `max_snapshots` and `max_vault_mb`, safely pruning expired manifests and sweeping only unreferenced `.blob` files without breaking any surviving snapshots.
- **Real-Time Debounced `watchdog` Daemon + Windows System Tray (`pystray`):** Coalesces rapid file saves using configurable per-job debounce timers, supports optional periodic scheduled snapshots, and runs cleanly in the Windows tray (`Open Studio`, `Backup All Now`, `Pause/Resume Daemon`, `Exit`).
- **Point-in-Time File Browser & Granular Restore:** Search files inside any historical snapshot and restore a single file directly to its original location or a safe recovery path—or reconstruct an entire snapshot into a target directory.
- **Built-In Unified Version Text Diff:** Compare any two historical snapshots of a text or source code file with Emerald (`+`), Crimson (`-`), and Azure (`@@`) syntax highlighting (plus safe binary-file detection).
- **Cryptographic Vault Integrity Verifier:** One-click `SHA-256` vault scrub that parses every manifest, decompresses every referenced blob, and detects `MISSING_BLOB`, `HASH_MISMATCH`, `DECOMPRESS_ERROR`, or `CORRUPT_MANIFEST` anomalies.
- **`.gitignore`-Style Exclusion Presets:** Ships with ready-to-use presets (`Python / Node Dev`, `Documents Only`, `Minimal`) and custom glob rules (e.g., `.git`, `.venv`, `node_modules`, `__pycache__`, `*.tmp`, `build/*`), plus automatic recursion protection if a vault is placed inside a source directory.
- **One-Click Demo Workspace:** Click **✨ Seed Demo Workspace** on first launch to explore 2 pre-populated differential snapshots (including modified code and an accidentally deleted draft file).

---

## Architecture & Vault Layout

### Project Directory Tree

```text
local-backup-versioning-daemon/
├── .env.example
├── .gitignore
├── pyproject.toml
├── requirements.txt
├── run_local.bat
├── build_windows.spec
├── assets/
│   └── app_icon.ico                 # Multi-resolution Vault-Charcoal & Brass-Azure icon
├── installer/
│   └── setup.iss                    # Inno Setup 6 Windows Installer script
├── scripts/
│   ├── generate_icon.py             # Programmatic Pillow icon generator
│   ├── build_exe.bat                # pytest + icon + PyInstaller standalone .exe pipeline
│   └── build_installer.bat          # Automated exe + Inno Setup compiler (with fallback)
├── src/
│   ├── main.py                      # High-DPI Windows entry point
│   ├── core/
│   │   ├── snapshot_engine.py       # SHA-256 differential scanner & compressed blob vault
│   │   ├── retention_manager.py     # Rolling retention & mark-and-sweep blob GC
│   │   ├── restore_engine.py        # Granular/full restore & unified text version diff
│   │   ├── integrity_verifier.py    # Full cryptographic SHA-256 vault scrub
│   │   └── watcher_daemon.py        # Debounced watchdog observer & periodic scheduler
│   ├── gui/
│   │   ├── app.py                   # Studio shell, thread-safe queue poller & pystray tray
│   │   ├── styles.py                # Deep Vault-Charcoal & Burnished Brass-Azure theme
│   │   └── components/
│   │       ├── toolbar.py           # Top command bar (Jobs, Daemon, Integrity, Tray)
│   │       ├── kpi_strip.py         # 5-card live vault telemetry strip
│   │       ├── job_list.py          # Watched directory sidebar & Add/Edit Job Wizard
│   │       └── snapshot_explorer.py # 4-tab Timeline, File Browser, Diff & Audit Log
│   ├── models/
│   │   └── backup_models.py         # Strongly-typed dataclass domain models
│   └── utils/
│       ├── config.py                # .env loader & atomic ~/.local_backup_daemon/jobs.json
│       ├── pattern_matcher.py       # .gitignore-style exclusion matcher & presets
│       └── logger.py                # Rotating file logger & GUI queue sink
└── tests/
    ├── conftest.py
    ├── test_snapshot_and_retention.py
    ├── test_restore_and_integrity.py
    └── test_watcher_and_exclusions.py
```

### Content-Addressed Vault Layout

```text
<vault_dir>/
├── blobs/
│   ├── 3a/
│   │   └── 3a7bd3e2360a3d29eea436fcfb7e44c735d117c42d1c1835420b6b9942dd4f1b.blob
│   └── f1/
│       └── f1945cd6c19e56b3c1c78943ef5ec18116907a4ca1efc40a57d48ab1db7adfc5.blob
└── manifests/
    ├── snap_20261211_230000_a1b2c3.json   # Lightweight point-in-time file tree + SHA-256 refs
    └── snap_20261211_230512_d4e5f6.json
```

Each `.blob` file stores a 4-byte codec header (`ZLB1` or `LZM1`) followed by the compressed payload, enabling mixed `zlib`/`lzma` vaults and lossless SHA-256 verification during every restore and integrity scrub.

---

## Quickstart Guide

### Option 1: Windows Installer (Recommended for End Users)
1. Download `LocalBackupDaemon_Setup.exe` from the **GitHub Releases** page.
2. Run the setup wizard to install to `%LOCALAPPDATA%\Programs\LocalBackupDaemon` (or `Program Files`) with optional Desktop & Start Menu shortcuts.
3. Launch **Automated Local Backup & Versioning Daemon** and click **✨ Seed Demo Workspace** or **+ Add Watch Job...**.

### Option 2: One-Click Local Source Launcher (`run_local.bat`)
1. Clone the repository:
   ```powershell
   git clone https://github.com/aniket296/local-backup-versioning-daemon.git
   cd local-backup-versioning-daemon
   ```
2. Double-click `run_local.bat` (or run `.\run_local.bat` from PowerShell).
   It automatically creates `.venv`, installs dependencies, generates `assets\app_icon.ico`, and launches the High-DPI studio.

### Option 3: Developer Terminal Setup
```powershell
git clone https://github.com/aniket296/local-backup-versioning-daemon.git
cd local-backup-versioning-daemon
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -e ".[dev]"
python scripts/generate_icon.py
python -m src.main
```

### Option 4: Rebuilding the Standalone `.exe` & Windows Installer
- **Standalone Portable Executable (`dist\LocalBackupDaemon.exe`):**
  ```powershell
  scripts\build_exe.bat
  ```
- **Windows Setup Installer (`dist_installer\LocalBackupDaemon_Setup.exe`):**
  ```powershell
  scripts\build_installer.bat
  ```
  *(Requires [Inno Setup 6](https://jrsoftware.org/isdl.php); if `ISCC.exe` is not installed, the script exits cleanly after building `dist\LocalBackupDaemon.exe`.)*

---

## Tech Stack & Testing

| Layer | Technology | Purpose |
| :--- | :--- | :--- |
| **Core Language** | Python 3.11+ (`hashlib`, `zlib`, `lzma`, `difflib`) | SHA-256 content-addressed vault, differential compression & unified diff |
| **Filesystem Watcher** | `watchdog` | Real-time OS directory change events with per-job debouncing |
| **Desktop Studio UI** | `tkinter` / `ttk` (High-DPI `clam` theme) | Native Windows Vault-Charcoal & Burnished Brass-Azure studio |
| **System Tray Daemon** | `pystray` + `Pillow` | Background Windows tray service & programmatic multi-res `.ico` |
| **Configuration** | `python-dotenv` + atomic JSON | `.env` defaults & crash-safe `~/.local_backup_daemon/jobs.json` |
| **Packaging** | `PyInstaller` + `Inno Setup 6` | Standalone `LocalBackupDaemon.exe` & Windows Setup installer |
| **Testing** | `pytest` | Automated unit & integration test suite |

### Running the Test Suite

```powershell
pytest -v
```
