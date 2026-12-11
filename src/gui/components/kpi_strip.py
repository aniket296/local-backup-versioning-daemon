"""Five-card vault KPI summary strip for live backup telemetry."""

from __future__ import annotations

import tkinter as tk
from tkinter import ttk

from src.gui.styles import COLORS, FONTS, format_bytes
from src.models.backup_models import DaemonState


class _KpiCard(tk.Frame):
    """Single elevated metric card with top accent stripe, value, and subtitle."""

    def __init__(self, parent: tk.Widget, title: str, accent: str) -> None:
        super().__init__(
            parent,
            bg=COLORS["bg_surface"],
            highlightbackground=COLORS["border"],
            highlightthickness=1,
            bd=0,
        )
        self._stripe = tk.Frame(self, height=3, bg=accent)
        self._stripe.pack(fill=tk.X, side=tk.TOP)

        body = tk.Frame(self, bg=COLORS["bg_surface"], padx=12, pady=8)
        body.pack(fill=tk.BOTH, expand=True)

        self._title_lbl = tk.Label(
            body,
            text=title.upper(),
            bg=COLORS["bg_surface"],
            fg=COLORS["text_muted"],
            font=FONTS["kpi_label"],
            anchor=tk.W,
        )
        self._title_lbl.pack(fill=tk.X)

        self._value_lbl = tk.Label(
            body,
            text="—",
            bg=COLORS["bg_surface"],
            fg=COLORS["text_primary"],
            font=FONTS["kpi_value"],
            anchor=tk.W,
        )
        self._value_lbl.pack(fill=tk.X, pady=(2, 0))

        self._sub_lbl = tk.Label(
            body,
            text="",
            bg=COLORS["bg_surface"],
            fg=COLORS["text_muted"],
            font=FONTS["small"],
            anchor=tk.W,
        )
        self._sub_lbl.pack(fill=tk.X)

    def set_data(self, value: str, subtitle: str, accent: str | None = None) -> None:
        self._value_lbl.configure(text=value)
        self._sub_lbl.configure(text=subtitle)
        if accent is not None:
            self._stripe.configure(bg=accent)
            self._value_lbl.configure(fg=accent)


class KpiStrip(ttk.Frame):
    """5-card studio KPI telemetry strip."""

    def __init__(self, parent: tk.Widget) -> None:
        super().__init__(parent, padding=(14, 10, 14, 6))
        for col in range(5):
            self.columnconfigure(col, weight=1, uniform="kpi")

        self.card_jobs = _KpiCard(self, "Protected Jobs", COLORS["accent_brass"])
        self.card_jobs.grid(row=0, column=0, sticky="nsew", padx=(0, 8))

        self.card_snapshots = _KpiCard(self, "Total Snapshots", COLORS["accent_azure"])
        self.card_snapshots.grid(row=0, column=1, sticky="nsew", padx=(0, 8))

        self.card_space = _KpiCard(self, "Space Saved", COLORS["accent_emerald"])
        self.card_space.grid(row=0, column=2, sticky="nsew", padx=(0, 8))

        self.card_daemon = _KpiCard(self, "Daemon Status", COLORS["accent_emerald"])
        self.card_daemon.grid(row=0, column=3, sticky="nsew", padx=(0, 8))

        self.card_integrity = _KpiCard(self, "Vault Integrity", COLORS["text_muted"])
        self.card_integrity.grid(row=0, column=4, sticky="nsew")

        # Initialize defaults
        self.update_metrics(
            active_jobs=0,
            total_jobs=0,
            total_snapshots=0,
            space_saved_pct=0.0,
            physical_bytes=0,
            daemon_state=DaemonState.STOPPED,
            integrity_status="UNCHECKED",
            integrity_detail="Run scrub to verify SHA-256 blobs",
        )

    def update_metrics(
        self,
        *,
        active_jobs: int,
        total_jobs: int,
        total_snapshots: int,
        space_saved_pct: float,
        physical_bytes: int,
        daemon_state: DaemonState,
        integrity_status: str = "UNCHECKED",
        integrity_detail: str = "",
        snapshot_scope: str = "Selected vault",
    ) -> None:
        """Refresh all 5 KPI cards with current studio metrics."""
        self.card_jobs.set_data(
            f"{active_jobs} / {total_jobs}",
            "Active / Total configured",
            COLORS["accent_brass"],
        )

        self.card_snapshots.set_data(
            f"{total_snapshots:,}",
            snapshot_scope,
            COLORS["accent_azure"],
        )

        self.card_space.set_data(
            f"{space_saved_pct:.1f}%",
            f"Vault on disk: {format_bytes(physical_bytes)}",
            COLORS["accent_emerald"],
        )

        if daemon_state == DaemonState.RUNNING:
            self.card_daemon.set_data(
                "🟢 WATCHING",
                "Real-time debounced monitor",
                COLORS["accent_emerald"],
            )
        elif daemon_state == DaemonState.PAUSED:
            self.card_daemon.set_data(
                "🟡 PAUSED",
                "Automatic backups suspended",
                COLORS["accent_amber"],
            )
        else:
            self.card_daemon.set_data(
                "⚪ STOPPED",
                "Daemon inactive",
                COLORS["text_muted"],
            )

        status_upper = integrity_status.upper()
        if status_upper == "VERIFIED":
            self.card_integrity.set_data(
                "✅ VERIFIED",
                integrity_detail or "All SHA-256 blobs valid",
                COLORS["accent_emerald"],
            )
        elif status_upper == "ISSUES":
            self.card_integrity.set_data(
                "❌ ISSUES FOUND",
                integrity_detail or "Inspect integrity log",
                COLORS["accent_crimson"],
            )
        else:
            self.card_integrity.set_data(
                "⚪ UNCHECKED",
                integrity_detail or "Run scrub to verify SHA-256 blobs",
                COLORS["text_muted"],
            )
