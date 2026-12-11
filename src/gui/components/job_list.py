"""Watched directory job list sidebar and modal Add/Edit BackupJob configuration wizard."""

from __future__ import annotations

import uuid
import tkinter as tk
from pathlib import Path
from tkinter import filedialog, messagebox, ttk
from typing import Callable, Optional

from src.gui.styles import COLORS, FONTS
from src.models.backup_models import BackupJob, CompressionMode
from src.utils.config import AppSettings
from src.utils.pattern_matcher import DEFAULT_EXCLUSION_PRESETS


class JobConfigWizard(tk.Toplevel):
    """Modal wizard dialog for creating or editing a BackupJob."""

    def __init__(
        self,
        parent: tk.Widget,
        settings: AppSettings,
        existing_job: Optional[BackupJob] = None,
    ) -> None:
        super().__init__(parent)
        self.result: Optional[BackupJob] = None
        self._existing = existing_job
        self._settings = settings

        self.title("Edit Watch Job" if existing_job else "Add Watch Job")
        self.configure(bg=COLORS["bg_surface"])
        self.resizable(False, False)
        self.transient(parent.winfo_toplevel())
        self.grab_set()

        self.name_var = tk.StringVar(value=existing_job.name if existing_job else "")
        self.source_var = tk.StringVar(value=existing_job.source_dir if existing_job else "")
        self.vault_var = tk.StringVar(value=existing_job.vault_dir if existing_job else "")
        self.preset_var = tk.StringVar(value="Python / Node Dev")
        initial_patterns = (
            ", ".join(existing_job.exclude_patterns)
            if existing_job
            else ", ".join(DEFAULT_EXCLUSION_PRESETS["Python / Node Dev"])
        )
        self.excludes_var = tk.StringVar(value=initial_patterns)
        self.debounce_var = tk.StringVar(
            value=str(
                existing_job.debounce_seconds if existing_job else settings.default_debounce_seconds
            )
        )
        self.interval_var = tk.StringVar(
            value=str(existing_job.interval_minutes if existing_job else 0)
        )
        self.max_snaps_var = tk.StringVar(
            value=str(
                existing_job.max_snapshots if existing_job else settings.default_max_snapshots
            )
        )
        self.max_vault_var = tk.StringVar(
            value=str(
                existing_job.max_vault_mb if existing_job else settings.default_max_vault_mb
            )
        )
        self.compression_var = tk.StringVar(
            value=(
                existing_job.compression.value
                if existing_job
                else settings.default_compression_mode.value
            )
        )
        self.enabled_var = tk.BooleanVar(
            value=existing_job.enabled if existing_job else True
        )

        self._build_form()
        self.bind("<Escape>", lambda _e: self.destroy())
        self.update_idletasks()
        self._center_on_parent(parent)

    def _build_form(self) -> None:
        container = ttk.Frame(self, style="Surface.TFrame", padding=18)
        container.pack(fill=tk.BOTH, expand=True)
        container.columnconfigure(1, weight=1)

        ttk.Label(
            container,
            text="Configure Watched Directory & Vault Retention",
            style="Heading.TLabel",
        ).grid(row=0, column=0, columnspan=3, sticky="w", pady=(0, 12))

        # Job Name
        ttk.Label(container, text="Job Name:", style="Surface.TLabel").grid(
            row=1, column=0, sticky="w", pady=5, padx=(0, 10)
        )
        ttk.Entry(container, textvariable=self.name_var, width=48).grid(
            row=1, column=1, columnspan=2, sticky="ew", pady=5
        )

        # Source Directory
        ttk.Label(container, text="Source Directory:", style="Surface.TLabel").grid(
            row=2, column=0, sticky="w", pady=5, padx=(0, 10)
        )
        ttk.Entry(container, textvariable=self.source_var, width=40).grid(
            row=2, column=1, sticky="ew", pady=5
        )
        ttk.Button(container, text="Browse...", command=self._browse_source).grid(
            row=2, column=2, sticky="e", padx=(6, 0), pady=5
        )

        # Vault Directory
        ttk.Label(container, text="Backup Vault Dir:", style="Surface.TLabel").grid(
            row=3, column=0, sticky="w", pady=5, padx=(0, 10)
        )
        ttk.Entry(container, textvariable=self.vault_var, width=40).grid(
            row=3, column=1, sticky="ew", pady=5
        )
        ttk.Button(container, text="Browse...", command=self._browse_vault).grid(
            row=3, column=2, sticky="e", padx=(6, 0), pady=5
        )

        # Exclusion Preset
        ttk.Label(container, text="Exclusion Preset:", style="Surface.TLabel").grid(
            row=4, column=0, sticky="w", pady=5, padx=(0, 10)
        )
        preset_combo = ttk.Combobox(
            container,
            textvariable=self.preset_var,
            values=list(DEFAULT_EXCLUSION_PRESETS.keys()),
            state="readonly",
            width=28,
        )
        preset_combo.grid(row=4, column=1, sticky="w", pady=5)
        preset_combo.bind("<<ComboboxSelected>>", self._on_preset_selected)

        # Exclusion Patterns
        ttk.Label(container, text="Exclude Patterns:", style="Surface.TLabel").grid(
            row=5, column=0, sticky="w", pady=5, padx=(0, 10)
        )
        ttk.Entry(container, textvariable=self.excludes_var, width=48).grid(
            row=5, column=1, columnspan=2, sticky="ew", pady=5
        )
        ttk.Label(
            container,
            text="Comma-separated globs (e.g., .git, .venv, node_modules, *.tmp, build/*)",
            style="Muted.TLabel",
        ).grid(row=6, column=1, columnspan=2, sticky="w", pady=(0, 6))

        # Numeric grid
        grid = ttk.Frame(container, style="Surface.TFrame")
        grid.grid(row=7, column=0, columnspan=3, sticky="ew", pady=(4, 8))
        for col in range(4):
            grid.columnconfigure(col, weight=1)

        ttk.Label(grid, text="Debounce (sec):", style="Surface.TLabel").grid(
            row=0, column=0, sticky="w", pady=4
        )
        ttk.Entry(grid, textvariable=self.debounce_var, width=10).grid(
            row=0, column=1, sticky="w", padx=(6, 16), pady=4
        )

        ttk.Label(grid, text="Interval (min, 0=off):", style="Surface.TLabel").grid(
            row=0, column=2, sticky="w", pady=4
        )
        ttk.Entry(grid, textvariable=self.interval_var, width=10).grid(
            row=0, column=3, sticky="w", padx=(6, 0), pady=4
        )

        ttk.Label(grid, text="Max Snapshots:", style="Surface.TLabel").grid(
            row=1, column=0, sticky="w", pady=4
        )
        ttk.Entry(grid, textvariable=self.max_snaps_var, width=10).grid(
            row=1, column=1, sticky="w", padx=(6, 16), pady=4
        )

        ttk.Label(grid, text="Max Vault (MB):", style="Surface.TLabel").grid(
            row=1, column=2, sticky="w", pady=4
        )
        ttk.Entry(grid, textvariable=self.max_vault_var, width=10).grid(
            row=1, column=3, sticky="w", padx=(6, 0), pady=4
        )

        ttk.Label(grid, text="Compression:", style="Surface.TLabel").grid(
            row=2, column=0, sticky="w", pady=4
        )
        ttk.Combobox(
            grid,
            textvariable=self.compression_var,
            values=[CompressionMode.ZLIB.value, CompressionMode.LZMA.value],
            state="readonly",
            width=12,
        ).grid(row=2, column=1, sticky="w", padx=(6, 16), pady=4)

        ttk.Checkbutton(
            grid,
            text="Enable real-time watching",
            variable=self.enabled_var,
        ).grid(row=2, column=2, columnspan=2, sticky="w", pady=4)

        # Action buttons
        btn_row = ttk.Frame(container, style="Surface.TFrame")
        btn_row.grid(row=8, column=0, columnspan=3, sticky="e", pady=(12, 0))
        ttk.Button(btn_row, text="Cancel", command=self.destroy).pack(side=tk.RIGHT, padx=(8, 0))
        ttk.Button(
            btn_row,
            text="Save Watch Job",
            style="Brass.TButton",
            command=self._on_save,
        ).pack(side=tk.RIGHT)

    def _browse_source(self) -> None:
        chosen = filedialog.askdirectory(title="Select Source Directory to Protect")
        if chosen:
            self.source_var.set(chosen)
            if not self.name_var.get().strip():
                self.name_var.set(Path(chosen).name or "Watched Folder")

    def _browse_vault(self) -> None:
        chosen = filedialog.askdirectory(title="Select Local Backup Vault Directory")
        if chosen:
            self.vault_var.set(chosen)

    def _on_preset_selected(self, _event: tk.Event) -> None:
        preset = DEFAULT_EXCLUSION_PRESETS.get(self.preset_var.get())
        if preset is not None:
            self.excludes_var.set(", ".join(preset))

    def validate_and_build(self) -> tuple[Optional[BackupJob], Optional[str]]:
        """Validate form fields and construct a BackupJob, or return (None, error_message)."""
        name = self.name_var.get().strip()
        source = self.source_var.get().strip()
        vault = self.vault_var.get().strip()

        if not name:
            return None, "Please enter a Job Name."
        if not source or not Path(source).is_dir():
            return None, "Please choose an existing Source Directory."
        if not vault:
            return None, "Please choose a Backup Vault Directory."

        try:
            debounce = int(self.debounce_var.get().strip())
            interval = int(self.interval_var.get().strip())
            max_snaps = int(self.max_snaps_var.get().strip())
            max_vault = int(self.max_vault_var.get().strip())
        except ValueError:
            return None, "Debounce, Interval, Max Snapshots, and Max Vault MB must be integers."

        if debounce < 1:
            return None, "Debounce Seconds must be at least 1."
        if interval < 0:
            return None, "Interval Minutes cannot be negative (use 0 to disable)."
        if max_snaps < 1:
            return None, "Max Snapshots must be at least 1."
        if max_vault < 1:
            return None, "Max Vault MB must be at least 1."

        patterns = [p.strip() for p in self.excludes_var.get().split(",") if p.strip()]
        compression = CompressionMode(self.compression_var.get().strip().lower())

        job = BackupJob(
            job_id=self._existing.job_id if self._existing else f"job_{uuid.uuid4().hex[:8]}",
            name=name,
            source_dir=source,
            vault_dir=vault,
            exclude_patterns=patterns,
            debounce_seconds=debounce,
            interval_minutes=interval,
            max_snapshots=max_snaps,
            max_vault_mb=max_vault,
            compression=compression,
            enabled=bool(self.enabled_var.get()),
            last_snapshot_at=self._existing.last_snapshot_at if self._existing else None,
        )
        return job, None

    def _on_save(self) -> None:
        job, err = self.validate_and_build()
        if err is not None:
            messagebox.showerror("Invalid Watch Job", err, parent=self)
            return
        self.result = job
        self.destroy()

    def _center_on_parent(self, parent: tk.Widget) -> None:
        top = parent.winfo_toplevel()
        px = top.winfo_rootx() + (top.winfo_width() // 2) - (self.winfo_reqwidth() // 2)
        py = top.winfo_rooty() + (top.winfo_height() // 2) - (self.winfo_reqheight() // 2)
        self.geometry(f"+{max(40, px)}+{max(40, py)}")


class JobListPanel(ttk.Frame):
    """Left-hand sidebar displaying all configured BackupJobs and vault quick actions."""

    def __init__(
        self,
        parent: tk.Widget,
        on_select_job: Callable[[Optional[BackupJob]], None],
        on_edit_job: Callable[[BackupJob], None],
        on_remove_job: Callable[[BackupJob], None],
        on_open_vault: Callable[[BackupJob], None],
    ) -> None:
        super().__init__(parent, style="Surface.TFrame", padding=10)
        self._on_select_job = on_select_job
        self._on_edit_job = on_edit_job
        self._on_remove_job = on_remove_job
        self._on_open_vault = on_open_vault

        self._jobs: list[BackupJob] = []
        self._job_by_id: dict[str, BackupJob] = {}

        # Header
        header = ttk.Frame(self, style="Surface.TFrame")
        header.pack(fill=tk.X, pady=(0, 8))
        ttk.Label(header, text="WATCHED DIRECTORIES", style="Heading.TLabel").pack(side=tk.LEFT)
        self.count_lbl = ttk.Label(header, text="0 jobs", style="Muted.TLabel")
        self.count_lbl.pack(side=tk.RIGHT)

        # Treeview list
        list_frame = ttk.Frame(self, style="Surface.TFrame")
        list_frame.pack(fill=tk.BOTH, expand=True)

        self.tree = ttk.Treeview(
            list_frame,
            columns=("name", "retention"),
            show="headings",
            selectmode="browse",
        )
        self.tree.heading("name", text="Job / Status", anchor=tk.W)
        self.tree.heading("retention", text="Cap", anchor=tk.E)
        self.tree.column("name", width=210, anchor=tk.W)
        self.tree.column("retention", width=70, anchor=tk.E, stretch=False)

        vscroll = ttk.Scrollbar(list_frame, orient=tk.VERTICAL, command=self.tree.yview)
        self.tree.configure(yscrollcommand=vscroll.set)
        self.tree.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
        vscroll.pack(side=tk.RIGHT, fill=tk.Y)

        self.tree.bind("<<TreeviewSelect>>", self._handle_select)
        self.tree.bind("<Double-1>", lambda _e: self._trigger_edit())

        # Selected job summary box
        detail_box = tk.Frame(
            self,
            bg=COLORS["bg_canvas"],
            highlightbackground=COLORS["border"],
            highlightthickness=1,
            padx=10,
            pady=8,
        )
        detail_box.pack(fill=tk.X, pady=(8, 8))

        self.detail_source_var = tk.StringVar(value="Source: —")
        self.detail_vault_var = tk.StringVar(value="Vault: —")
        self.detail_meta_var = tk.StringVar(value="Last snapshot: Never")

        for var, fg in (
            (self.detail_source_var, COLORS["text_primary"]),
            (self.detail_vault_var, COLORS["text_muted"]),
            (self.detail_meta_var, COLORS["accent_azure"]),
        ):
            tk.Label(
                detail_box,
                textvariable=var,
                bg=COLORS["bg_canvas"],
                fg=fg,
                font=FONTS["mono_small"],
                anchor=tk.W,
                justify=tk.LEFT,
                wraplength=260,
            ).pack(fill=tk.X, pady=1)

        # Action buttons
        btn_row = ttk.Frame(self, style="Surface.TFrame")
        btn_row.pack(fill=tk.X)
        btn_row.columnconfigure(0, weight=1)
        btn_row.columnconfigure(1, weight=1)

        self.btn_edit = ttk.Button(btn_row, text="Edit Job", command=self._trigger_edit)
        self.btn_edit.grid(row=0, column=0, sticky="ew", padx=(0, 4), pady=(0, 6))

        self.btn_remove = ttk.Button(
            btn_row,
            text="Remove Job",
            style="Danger.TButton",
            command=self._trigger_remove,
        )
        self.btn_remove.grid(row=0, column=1, sticky="ew", padx=(4, 0), pady=(0, 6))

        self.btn_open_vault = ttk.Button(
            btn_row,
            text="📂 Open Vault Folder",
            command=self._trigger_open_vault,
        )
        self.btn_open_vault.grid(row=1, column=0, columnspan=2, sticky="ew")

        self._update_button_states(has_selection=False)

    def set_jobs(self, jobs: list[BackupJob], select_job_id: Optional[str] = None) -> None:
        """Populate the job list sidebar and restore or initialize selection."""
        current_id = select_job_id or self.get_selected_job_id()
        self._jobs = list(jobs)
        self._job_by_id = {job.job_id: job for job in self._jobs}

        for item in self.tree.get_children():
            self.tree.delete(item)

        for job in self._jobs:
            dot = "🟢" if job.enabled else "⚪"
            cap = f"{job.max_snapshots}x"
            self.tree.insert("", tk.END, iid=job.job_id, values=(f"{dot} {job.name}", cap))

        self.count_lbl.configure(text=f"{len(self._jobs)} job{'s' if len(self._jobs) != 1 else ''}")

        if current_id and current_id in self._job_by_id:
            self.tree.selection_set(current_id)
            self.tree.focus(current_id)
            self._update_detail_card(self._job_by_id[current_id])
            self._update_button_states(True)
        elif self._jobs:
            first_id = self._jobs[0].job_id
            self.tree.selection_set(first_id)
            self.tree.focus(first_id)
            self._update_detail_card(self._jobs[0])
            self._update_button_states(True)
            self._on_select_job(self._jobs[0])
        else:
            self._update_detail_card(None)
            self._update_button_states(False)
            self._on_select_job(None)

    def get_selected_job_id(self) -> Optional[str]:
        sel = self.tree.selection()
        return sel[0] if sel else None

    def get_selected_job(self) -> Optional[BackupJob]:
        job_id = self.get_selected_job_id()
        return self._job_by_id.get(job_id) if job_id else None

    def _handle_select(self, _event: tk.Event) -> None:
        job = self.get_selected_job()
        self._update_detail_card(job)
        self._update_button_states(job is not None)
        self._on_select_job(job)

    def _update_detail_card(self, job: Optional[BackupJob]) -> None:
        if job is None:
            self.detail_source_var.set("Source: —")
            self.detail_vault_var.set("Vault: —")
            self.detail_meta_var.set("Last snapshot: Never")
            return

        src_short = self._truncate_path(job.source_dir)
        vault_short = self._truncate_path(job.vault_dir)
        last_snap = job.last_snapshot_at[:19].replace("T", " ") + " UTC" if job.last_snapshot_at else "Never"
        self.detail_source_var.set(f"Source: {src_short}")
        self.detail_vault_var.set(f"Vault:  {vault_short}")
        self.detail_meta_var.set(
            f"Codec: {job.compression.value.upper()} | Cap: {job.max_snapshots}x / {job.max_vault_mb} MB | Last: {last_snap}"
        )

    def _update_button_states(self, has_selection: bool) -> None:
        state = tk.NORMAL if has_selection else tk.DISABLED
        self.btn_edit.configure(state=state)
        self.btn_remove.configure(state=state)
        self.btn_open_vault.configure(state=state)

    def _trigger_edit(self) -> None:
        job = self.get_selected_job()
        if job is not None:
            self._on_edit_job(job)

    def _trigger_remove(self) -> None:
        job = self.get_selected_job()
        if job is not None:
            self._on_remove_job(job)

    def _trigger_open_vault(self) -> None:
        job = self.get_selected_job()
        if job is not None:
            self._on_open_vault(job)

    @staticmethod
    def _truncate_path(raw: str, max_len: int = 38) -> str:
        if len(raw) <= max_len:
            return raw
        return "..." + raw[-(max_len - 3) :]
