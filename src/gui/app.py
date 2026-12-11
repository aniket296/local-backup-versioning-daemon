"""Main Native Windows Backup Vault Studio Tkinter application shell."""

from __future__ import annotations

from pathlib import Path
from typing import Optional
import tkinter as tk
from tkinter import ttk

from src.gui.components.kpi_strip import KpiStrip
from src.gui.components.toolbar import StudioToolbar
from src.gui.styles import COLORS, apply_vault_theme, resolve_asset_path
from src.models.backup_models import BackupJob, DaemonState
from src.utils.config import load_app_settings, load_jobs


class BackupVaultStudioApp:
    """High-DPI Windows Desktop Studio for Automated Local Backup & Versioning Daemon."""

    def __init__(self, root: tk.Tk, state_dir: Optional[Path] = None) -> None:
        self.root = root
        self.state_dir = state_dir
        self.settings = load_app_settings()
        self.jobs: list[BackupJob] = load_jobs(state_dir=self.state_dir)
        self._daemon_state: DaemonState = DaemonState.STOPPED

        self.root.title("Automated Local Backup & Versioning Daemon")
        self.root.geometry("1280x780")
        self.root.minsize(1040, 660)

        apply_vault_theme(self.root)
        self._apply_window_icon()

        self.toolbar = StudioToolbar(
            self.root,
            on_add_job=self._handle_add_job,
            on_backup_now=self._handle_backup_now,
            on_seed_demo=self._handle_seed_demo,
            on_toggle_daemon=self._handle_toggle_daemon,
            on_verify_integrity=self._handle_verify_integrity,
            on_minimize_tray=self._handle_minimize_tray,
        )
        self.toolbar.pack(fill=tk.X, side=tk.TOP)

        self.kpi_strip = KpiStrip(self.root)
        self.kpi_strip.pack(fill=tk.X, side=tk.TOP)

        self.workspace_pane = ttk.PanedWindow(self.root, orient=tk.HORIZONTAL)
        self.workspace_pane.pack(fill=tk.BOTH, expand=True, padx=14, pady=(4, 8))

        self.status_var = tk.StringVar(value="Vault Studio ready.")
        status_bar = ttk.Frame(self.root, style="StatusBar.TFrame", padding=(14, 6))
        status_bar.pack(fill=tk.X, side=tk.BOTTOM)
        tk.Frame(status_bar, height=1, bg=COLORS["border"]).place(
            relx=0, rely=0, relwidth=1.0, anchor=tk.NW
        )
        ttk.Label(
            status_bar,
            textvariable=self.status_var,
            style="Muted.TLabel",
        ).pack(side=tk.LEFT)

        self._refresh_kpis()

    def _apply_window_icon(self) -> None:
        icon_path = resolve_asset_path("assets/app_icon.ico")
        if icon_path.exists():
            try:
                self.root.iconbitmap(default=str(icon_path))
            except tk.TclError:
                pass

    def _refresh_kpis(self) -> None:
        active = sum(1 for j in self.jobs if j.enabled)
        self.kpi_strip.update_metrics(
            active_jobs=active,
            total_jobs=len(self.jobs),
            total_snapshots=0,
            space_saved_pct=0.0,
            physical_bytes=0,
            daemon_state=self._daemon_state,
        )

    def _handle_add_job(self) -> None:
        self.status_var.set("Opening Add Watch Job wizard...")

    def _handle_backup_now(self) -> None:
        self.status_var.set("Backup trigger requested.")

    def _handle_seed_demo(self) -> None:
        self.status_var.set("Demo workspace action ready.")

    def _handle_toggle_daemon(self) -> None:
        if self._daemon_state == DaemonState.PAUSED:
            self._daemon_state = DaemonState.RUNNING
            self.toolbar.set_daemon_paused(False)
            self.status_var.set("Background daemon resumed.")
        else:
            self._daemon_state = DaemonState.PAUSED
            self.toolbar.set_daemon_paused(True)
            self.status_var.set("Background daemon paused.")
        self._refresh_kpis()

    def _handle_verify_integrity(self) -> None:
        self.status_var.set("Vault integrity verification requested.")

    def _handle_minimize_tray(self) -> None:
        self.root.withdraw()
        self.status_var.set("Minimized to system tray.")
