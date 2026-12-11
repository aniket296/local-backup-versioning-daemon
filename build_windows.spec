# -*- mode: python ; coding: utf-8 -*-
"""PyInstaller specification for Automated Local Backup & Versioning Daemon."""

from PyInstaller.utils.hooks import collect_submodules

hidden_imports = [
    "watchdog",
    "watchdog.observers",
    "watchdog.observers.read_directory_changes",
    "watchdog.events",
    "pystray",
    "pystray._win32",
    "PIL",
    "PIL.Image",
    "PIL.ImageDraw",
    "dotenv",
]
hidden_imports += collect_submodules("watchdog.observers")

a = Analysis(
    ["src/main.py"],
    pathex=["."],
    binaries=[],
    datas=[
        ("assets/app_icon.ico", "assets"),
    ],
    hiddenimports=hidden_imports,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=[],
    noarchive=False,
    optimize=0,
)

pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    a.binaries,
    a.datas,
    [],
    name="LocalBackupDaemon",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=True,
    upx_exclude=[],
    runtime_tmpdir=None,
    console=False,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
    icon="assets/app_icon.ico",
)
