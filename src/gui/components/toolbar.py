"""Top studio action toolbar with grouped vault, daemon, and tray controls."""

from __future__ import annotations

import tkinter as tk
from tkinter import ttk
from typing import Callable

from src.gui.styles import COLORS


class StudioToolbar(ttk.Frame):
    """Top studio command bar grouping Jobs/Vault, Daemon Control, and System Tray actions."""

    def __init__(
        self,
        parent: tk.Widget,
        on_add_job: Callable[[], None],
        on_backup_now: Callable[[], None],
        on_seed_demo: Callable[[], None],
        on_toggle_daemon: Callable[[], None],
        on_verify_integrity: Callable[[], None],
        on_minimize_tray: Callable[[], None],
    ) -> None:
        super().__init__(parent, style="Toolbar.TFrame", padding=(14, 10))

        # Brand title on the left
        brand_frame = ttk.Frame(self, style="Toolbar.TFrame")
        brand_frame.pack(side=tk.LEFT, padx=(0, 16))
        ttk.Label(
            brand_frame,
            text="LOCAL BACKUP VAULT",
            style="BrandTitle.TLabel",
        ).pack(anchor=tk.W)
        ttk.Label(
            brand_frame,
            text="SHA-256 Differential Versioning & Continuous Daemon",
            style="Muted.TLabel",
        ).pack(anchor=tk.W)

        # Separator
        ttk.Separator(self, orient=tk.VERTICAL).pack(side=tk.LEFT, fill=tk.Y, padx=10, pady=2)

        # Group 1: Jobs & Vault
        jobs_group = ttk.Frame(self, style="Toolbar.TFrame")
        jobs_group.pack(side=tk.LEFT)

        self.btn_add_job = ttk.Button(
            jobs_group,
            text="+ Add Watch Job...",
            style="Brass.TButton",
            command=on_add_job,
        )
        self.btn_add_job.pack(side=tk.LEFT, padx=(0, 6))

        self.btn_backup_now = ttk.Button(
            jobs_group,
            text="⚡ Backup Now",
            style="Azure.TButton",
            command=on_backup_now,
        )
        self.btn_backup_now.pack(side=tk.LEFT, padx=(0, 6))

        self.btn_seed_demo = ttk.Button(
            jobs_group,
            text="✨ Seed Demo Workspace",
            command=on_seed_demo,
        )
        self.btn_seed_demo.pack(side=tk.LEFT, padx=(0, 6))

        # Separator
        ttk.Separator(self, orient=tk.VERTICAL).pack(side=tk.LEFT, fill=tk.Y, padx=10, pady=2)

        # Group 2: Daemon Control & Integrity
        daemon_group = ttk.Frame(self, style="Toolbar.TFrame")
        daemon_group.pack(side=tk.LEFT)

        self.btn_toggle_daemon = ttk.Button(
            daemon_group,
            text="⏸ Pause Daemon",
            command=on_toggle_daemon,
        )
        self.btn_toggle_daemon.pack(side=tk.LEFT, padx=(0, 6))

        self.btn_verify = ttk.Button(
            daemon_group,
            text="🛡️ Verify Vault Integrity",
            command=on_verify_integrity,
        )
        self.btn_verify.pack(side=tk.LEFT, padx=(0, 6))

        # Group 3: Tray (right-aligned)
        self.btn_tray = ttk.Button(
            self,
            text="📥 Minimize to Tray",
            command=on_minimize_tray,
        )
        self.btn_tray.pack(side=tk.RIGHT)

        # Bottom precision divider line
        divider = tk.Frame(self, height=1, bg=COLORS["border"])
        divider.place(relx=0, rely=1.0, relwidth=1.0, anchor=tk.SW)

    def set_daemon_paused(self, paused: bool) -> None:
        """Update Pause/Resume toggle label to reflect live daemon state."""
        if paused:
            self.btn_toggle_daemon.configure(text="▶ Resume Daemon")
        else:
            self.btn_toggle_daemon.configure(text="⏸ Pause Daemon")
