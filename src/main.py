"""Application entry point with Windows High-DPI awareness."""

from __future__ import annotations

import ctypes
import sys
import tkinter as tk

from src.gui.app import BackupVaultStudioApp


def enable_high_dpi() -> None:
    """Enable per-monitor / system DPI awareness on Windows 10/11."""
    if sys.platform != "win32":
        return
    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(1)
    except Exception:
        try:
            ctypes.windll.user32.SetProcessDPIAware()
        except Exception:
            pass


def main() -> int:
    """Launch the Automated Local Backup & Versioning Daemon Studio."""
    enable_high_dpi()
    root = tk.Tk()
    app = BackupVaultStudioApp(root)
    try:
        root.mainloop()
    finally:
        app.shutdown()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
