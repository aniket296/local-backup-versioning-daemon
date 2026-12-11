"""Tabbed Snapshot Timeline, Point-in-Time File Browser/Restore, Version Text Diff, and Audit Log."""

from __future__ import annotations

import tkinter as tk
from tkinter import ttk
from typing import Callable, Optional

from src.gui.styles import COLORS, FONTS, format_bytes
from src.models.backup_models import DaemonEvent, FileEntry, SnapshotManifest


class SnapshotExplorer(ttk.Frame):
    """Right-hand 4-tab workspace for browsing snapshots, restoring files, diffing, and logs."""

    def __init__(
        self,
        parent: tk.Widget,
        on_restore_full: Callable[[SnapshotManifest], None],
        on_restore_file: Callable[[SnapshotManifest, str], None],
        on_compute_diff: Callable[[SnapshotManifest, SnapshotManifest, str], str],
    ) -> None:
        super().__init__(parent, style="Surface.TFrame", padding=10)
        self._on_restore_full = on_restore_full
        self._on_restore_file = on_restore_file
        self._on_compute_diff = on_compute_diff

        self._snapshots: list[SnapshotManifest] = []
        self._snapshot_by_id: dict[str, SnapshotManifest] = {}
        self._active_snapshot: Optional[SnapshotManifest] = None
        self._active_files: list[FileEntry] = []

        self.notebook = ttk.Notebook(self)
        self.notebook.pack(fill=tk.BOTH, expand=True)

        self._build_timeline_tab()
        self._build_file_browser_tab()
        self._build_diff_tab()
        self._build_audit_log_tab()

    # ------------------------------------------------------------------
    # Tab 1: Snapshot Timeline
    # ------------------------------------------------------------------
    def _build_timeline_tab(self) -> None:
        tab = ttk.Frame(self.notebook, style="Surface.TFrame", padding=10)
        self.notebook.add(tab, text="🕒 Snapshot Timeline")

        bar = ttk.Frame(tab, style="Surface.TFrame")
        bar.pack(fill=tk.X, pady=(0, 8))

        self.timeline_header_var = tk.StringVar(value="Select a watched directory to view snapshots.")
        ttk.Label(bar, textvariable=self.timeline_header_var, style="Muted.TLabel").pack(
            side=tk.LEFT
        )

        self.btn_restore_full = ttk.Button(
            bar,
            text="📂 Restore Full Snapshot...",
            style="Brass.TButton",
            command=self._handle_restore_full,
            state=tk.DISABLED,
        )
        self.btn_restore_full.pack(side=tk.RIGHT, padx=(6, 0))

        self.btn_inspect_files = ttk.Button(
            bar,
            text="🔍 Inspect Files",
            style="Azure.TButton",
            command=self._handle_inspect_files,
            state=tk.DISABLED,
        )
        self.btn_inspect_files.pack(side=tk.RIGHT)

        tree_wrap = ttk.Frame(tab, style="Surface.TFrame")
        tree_wrap.pack(fill=tk.BOTH, expand=True)

        cols = (
            "snapshot_id",
            "timestamp",
            "trigger",
            "files",
            "changed",
            "deduped",
            "logical",
            "new_stored",
        )
        self.timeline_tree = ttk.Treeview(
            tree_wrap,
            columns=cols,
            show="headings",
            selectmode="browse",
        )
        headings = [
            ("snapshot_id", "Snapshot ID", 195, tk.W),
            ("timestamp", "Timestamp (UTC)", 155, tk.W),
            ("trigger", "Trigger", 90, tk.CENTER),
            ("files", "Files", 60, tk.E),
            ("changed", "Changed", 70, tk.E),
            ("deduped", "Deduped", 70, tk.E),
            ("logical", "Logical Size", 95, tk.E),
            ("new_stored", "New Stored", 95, tk.E),
        ]
        for col_id, label, width, anchor in headings:
            self.timeline_tree.heading(col_id, text=label, anchor=anchor)
            self.timeline_tree.column(col_id, width=width, anchor=anchor)

        vsb = ttk.Scrollbar(tree_wrap, orient=tk.VERTICAL, command=self.timeline_tree.yview)
        hsb = ttk.Scrollbar(tree_wrap, orient=tk.HORIZONTAL, command=self.timeline_tree.xview)
        self.timeline_tree.configure(yscrollcommand=vsb.set, xscrollcommand=hsb.set)
        self.timeline_tree.grid(row=0, column=0, sticky="nsew")
        vsb.grid(row=0, column=1, sticky="ns")
        hsb.grid(row=1, column=0, sticky="ew")
        tree_wrap.rowconfigure(0, weight=1)
        tree_wrap.columnconfigure(0, weight=1)

        self.timeline_tree.bind("<<TreeviewSelect>>", self._on_timeline_select)
        self.timeline_tree.bind("<Double-1>", lambda _e: self._handle_inspect_files())

    # ------------------------------------------------------------------
    # Tab 2: Point-in-Time File Browser & Restore
    # ------------------------------------------------------------------
    def _build_file_browser_tab(self) -> None:
        tab = ttk.Frame(self.notebook, style="Surface.TFrame", padding=10)
        self.notebook.add(tab, text="📁 Point-in-Time File Browser & Restore")

        top = ttk.Frame(tab, style="Surface.TFrame")
        top.pack(fill=tk.X, pady=(0, 8))

        self.browser_snap_var = tk.StringVar(value="Snapshot: None selected")
        ttk.Label(top, textvariable=self.browser_snap_var, style="Heading.TLabel").pack(
            side=tk.LEFT
        )

        self.btn_restore_file = ttk.Button(
            top,
            text="♻️ Restore Selected File...",
            style="Brass.TButton",
            command=self._handle_restore_file,
            state=tk.DISABLED,
        )
        self.btn_restore_file.pack(side=tk.RIGHT)

        search_row = ttk.Frame(tab, style="Surface.TFrame")
        search_row.pack(fill=tk.X, pady=(0, 8))
        ttk.Label(search_row, text="Filter files:", style="Muted.TLabel").pack(
            side=tk.LEFT, padx=(0, 8)
        )
        self.file_search_var = tk.StringVar()
        self.file_search_var.trace_add("write", lambda *_args: self._render_file_browser_rows())
        ttk.Entry(search_row, textvariable=self.file_search_var, width=44).pack(
            side=tk.LEFT, fill=tk.X, expand=True
        )
        self.file_count_var = tk.StringVar(value="0 files")
        ttk.Label(search_row, textvariable=self.file_count_var, style="Muted.TLabel").pack(
            side=tk.RIGHT, padx=(10, 0)
        )

        tree_wrap = ttk.Frame(tab, style="Surface.TFrame")
        tree_wrap.pack(fill=tk.BOTH, expand=True)

        self.files_tree = ttk.Treeview(
            tree_wrap,
            columns=("path", "size", "compressed", "sha256"),
            show="headings",
            selectmode="browse",
        )
        self.files_tree.heading("path", text="Relative Path", anchor=tk.W)
        self.files_tree.heading("size", text="Size", anchor=tk.E)
        self.files_tree.heading("compressed", text="Compressed", anchor=tk.E)
        self.files_tree.heading("sha256", text="SHA-256 (short)", anchor=tk.W)

        self.files_tree.column("path", width=380, anchor=tk.W)
        self.files_tree.column("size", width=95, anchor=tk.E)
        self.files_tree.column("compressed", width=105, anchor=tk.E)
        self.files_tree.column("sha256", width=155, anchor=tk.W)

        vsb = ttk.Scrollbar(tree_wrap, orient=tk.VERTICAL, command=self.files_tree.yview)
        self.files_tree.configure(yscrollcommand=vsb.set)
        self.files_tree.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
        vsb.pack(side=tk.RIGHT, fill=tk.Y)

        self.files_tree.bind("<<TreeviewSelect>>", self._on_file_select)

    # ------------------------------------------------------------------
    # Tab 3: Version Text Diff
    # ------------------------------------------------------------------
    def _build_diff_tab(self) -> None:
        tab = ttk.Frame(self.notebook, style="Surface.TFrame", padding=10)
        self.notebook.add(tab, text="🔀 Version Text Diff")

        controls = ttk.Frame(tab, style="Surface.TFrame")
        controls.pack(fill=tk.X, pady=(0, 8))

        ttk.Label(controls, text="Older:", style="Muted.TLabel").grid(
            row=0, column=0, sticky="w", padx=(0, 6), pady=3
        )
        self.diff_older_var = tk.StringVar()
        self.diff_older_combo = ttk.Combobox(
            controls, textvariable=self.diff_older_var, state="readonly", width=26
        )
        self.diff_older_combo.grid(row=0, column=1, sticky="ew", padx=(0, 12), pady=3)
        self.diff_older_combo.bind("<<ComboboxSelected>>", lambda _e: self._refresh_diff_files())

        ttk.Label(controls, text="Newer:", style="Muted.TLabel").grid(
            row=0, column=2, sticky="w", padx=(0, 6), pady=3
        )
        self.diff_newer_var = tk.StringVar()
        self.diff_newer_combo = ttk.Combobox(
            controls, textvariable=self.diff_newer_var, state="readonly", width=26
        )
        self.diff_newer_combo.grid(row=0, column=3, sticky="ew", padx=(0, 12), pady=3)
        self.diff_newer_combo.bind("<<ComboboxSelected>>", lambda _e: self._refresh_diff_files())

        ttk.Label(controls, text="File Path:", style="Muted.TLabel").grid(
            row=1, column=0, sticky="w", padx=(0, 6), pady=3
        )
        self.diff_file_var = tk.StringVar()
        self.diff_file_combo = ttk.Combobox(
            controls, textvariable=self.diff_file_var, state="readonly", width=48
        )
        self.diff_file_combo.grid(row=1, column=1, columnspan=3, sticky="ew", padx=(0, 12), pady=3)
        self.diff_file_combo.bind("<<ComboboxSelected>>", lambda _e: self.run_diff())

        self.btn_compare = ttk.Button(
            controls,
            text="Compare Versions",
            style="Azure.TButton",
            command=self.run_diff,
        )
        self.btn_compare.grid(row=0, column=4, rowspan=2, sticky="ns", pady=3)

        controls.columnconfigure(1, weight=1)
        controls.columnconfigure(3, weight=1)

        text_wrap = ttk.Frame(tab, style="Surface.TFrame")
        text_wrap.pack(fill=tk.BOTH, expand=True)

        self.diff_text = tk.Text(
            text_wrap,
            bg=COLORS["bg_canvas"],
            fg=COLORS["text_primary"],
            insertbackground=COLORS["accent_brass"],
            selectbackground="#263348",
            font=FONTS["mono"],
            wrap=tk.NONE,
            relief=tk.FLAT,
            highlightthickness=1,
            highlightbackground=COLORS["border"],
            padx=10,
            pady=8,
            state=tk.DISABLED,
        )
        vsb = ttk.Scrollbar(text_wrap, orient=tk.VERTICAL, command=self.diff_text.yview)
        hsb = ttk.Scrollbar(text_wrap, orient=tk.HORIZONTAL, command=self.diff_text.xview)
        self.diff_text.configure(yscrollcommand=vsb.set, xscrollcommand=hsb.set)
        self.diff_text.grid(row=0, column=0, sticky="nsew")
        vsb.grid(row=0, column=1, sticky="ns")
        hsb.grid(row=1, column=0, sticky="ew")
        text_wrap.rowconfigure(0, weight=1)
        text_wrap.columnconfigure(0, weight=1)

        # Syntax highlight tags
        self.diff_text.tag_configure(
            "diff_add",
            foreground=COLORS["accent_emerald"],
            background=COLORS["diff_add_bg"],
        )
        self.diff_text.tag_configure(
            "diff_del",
            foreground=COLORS["accent_crimson"],
            background=COLORS["diff_del_bg"],
        )
        self.diff_text.tag_configure(
            "diff_hunk",
            foreground=COLORS["accent_azure"],
            background=COLORS["diff_hunk_bg"],
        )
        self.diff_text.tag_configure("diff_header", foreground=COLORS["accent_brass"])
        self.diff_text.tag_configure("diff_ctx", foreground=COLORS["text_muted"])

    # ------------------------------------------------------------------
    # Tab 4: Live Daemon & Integrity Log
    # ------------------------------------------------------------------
    def _build_audit_log_tab(self) -> None:
        tab = ttk.Frame(self.notebook, style="Surface.TFrame", padding=10)
        self.notebook.add(tab, text="📜 Live Daemon & Integrity Log")

        bar = ttk.Frame(tab, style="Surface.TFrame")
        bar.pack(fill=tk.X, pady=(0, 8))
        ttk.Label(
            bar,
            text="Real-time watcher triggers, retention GC, and SHA-256 scrub results",
            style="Muted.TLabel",
        ).pack(side=tk.LEFT)
        ttk.Button(bar, text="Clear Log", command=self.clear_log).pack(side=tk.RIGHT)

        log_wrap = ttk.Frame(tab, style="Surface.TFrame")
        log_wrap.pack(fill=tk.BOTH, expand=True)

        self.log_text = tk.Text(
            log_wrap,
            bg=COLORS["bg_canvas"],
            fg=COLORS["text_primary"],
            font=FONTS["mono_small"],
            wrap=tk.WORD,
            relief=tk.FLAT,
            highlightthickness=1,
            highlightbackground=COLORS["border"],
            padx=10,
            pady=8,
            state=tk.DISABLED,
        )
        vsb = ttk.Scrollbar(log_wrap, orient=tk.VERTICAL, command=self.log_text.yview)
        self.log_text.configure(yscrollcommand=vsb.set)
        self.log_text.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
        vsb.pack(side=tk.RIGHT, fill=tk.Y)

        self.log_text.tag_configure("ts", foreground=COLORS["text_muted"])
        self.log_text.tag_configure("job", foreground=COLORS["accent_brass"])
        self.log_text.tag_configure("INFO", foreground=COLORS["accent_azure"])
        self.log_text.tag_configure("SUCCESS", foreground=COLORS["accent_emerald"])
        self.log_text.tag_configure("WARN", foreground=COLORS["accent_amber"])
        self.log_text.tag_configure("ERROR", foreground=COLORS["accent_crimson"])

    # ------------------------------------------------------------------
    # Public Data Binding API
    # ------------------------------------------------------------------
    def set_snapshots(self, job_name: Optional[str], snapshots: list[SnapshotManifest]) -> None:
        """Load snapshots for the selected job into Timeline, File Browser, and Diff dropdowns."""
        self._snapshots = list(snapshots)
        self._snapshot_by_id = {s.snapshot_id: s for s in self._snapshots}

        for item in self.timeline_tree.get_children():
            self.timeline_tree.delete(item)

        if not job_name:
            self.timeline_header_var.set("Select a watched directory to view snapshots.")
        elif not self._snapshots:
            self.timeline_header_var.set(f"{job_name}: No snapshots yet — click Backup Now.")
        else:
            self.timeline_header_var.set(
                f"{job_name}: {len(self._snapshots)} point-in-time snapshot(s) available."
            )

        for snap in self._snapshots:
            ts = snap.created_at[:19].replace("T", " ")
            self.timeline_tree.insert(
                "",
                tk.END,
                iid=snap.snapshot_id,
                values=(
                    snap.snapshot_id,
                    ts,
                    snap.trigger,
                    snap.total_files,
                    snap.changed_files,
                    snap.deduplicated_files,
                    format_bytes(snap.logical_bytes),
                    format_bytes(snap.stored_new_bytes),
                ),
            )

        # Populate diff snapshot dropdowns
        snap_ids = [s.snapshot_id for s in self._snapshots]
        self.diff_older_combo.configure(values=snap_ids)
        self.diff_newer_combo.configure(values=snap_ids)

        if len(snap_ids) >= 2:
            self.diff_newer_var.set(snap_ids[0])
            self.diff_older_var.set(snap_ids[1])
        elif len(snap_ids) == 1:
            self.diff_newer_var.set(snap_ids[0])
            self.diff_older_var.set(snap_ids[0])
        else:
            self.diff_newer_var.set("")
            self.diff_older_var.set("")

        self._refresh_diff_files()

        if self._snapshots:
            first_id = self._snapshots[0].snapshot_id
            self.timeline_tree.selection_set(first_id)
            self.timeline_tree.focus(first_id)
            self._load_snapshot_into_browser(self._snapshots[0])
            self.btn_restore_full.configure(state=tk.NORMAL)
            self.btn_inspect_files.configure(state=tk.NORMAL)
        else:
            self._load_snapshot_into_browser(None)
            self.btn_restore_full.configure(state=tk.DISABLED)
            self.btn_inspect_files.configure(state=tk.DISABLED)
            self.render_diff_text("Create at least two snapshots to compare file versions.")

    def render_diff_text(self, diff_content: str) -> None:
        """Render unified diff text with Emerald/Crimson/Azure syntax highlighting."""
        self.diff_text.configure(state=tk.NORMAL)
        self.diff_text.delete("1.0", tk.END)

        for line in diff_content.splitlines():
            if line.startswith("+++") or line.startswith("---"):
                tag = "diff_header"
            elif line.startswith("+"):
                tag = "diff_add"
            elif line.startswith("-"):
                tag = "diff_del"
            elif line.startswith("@@"):
                tag = "diff_hunk"
            else:
                tag = "diff_ctx"
            self.diff_text.insert(tk.END, line + "\n", tag)

        self.diff_text.configure(state=tk.DISABLED)

    def append_event(self, event: DaemonEvent) -> None:
        """Append a color-coded DaemonEvent entry to the Live Daemon & Integrity Log."""
        self.log_text.configure(state=tk.NORMAL)
        level_tag = event.level.upper() if event.level.upper() in {"INFO", "SUCCESS", "WARN", "ERROR"} else "INFO"
        self.log_text.insert(tk.END, f"[{event.timestamp}] ", "ts")
        self.log_text.insert(tk.END, f"{level_tag:<7} ", level_tag)
        self.log_text.insert(tk.END, f"[{event.job_name}] ", "job")
        self.log_text.insert(tk.END, f"{event.message}\n")
        self.log_text.see(tk.END)
        self.log_text.configure(state=tk.DISABLED)

    def clear_log(self) -> None:
        self.log_text.configure(state=tk.NORMAL)
        self.log_text.delete("1.0", tk.END)
        self.log_text.configure(state=tk.DISABLED)

    def select_audit_log_tab(self) -> None:
        self.notebook.select(3)

    # ------------------------------------------------------------------
    # Internal Handlers
    # ------------------------------------------------------------------
    def _get_selected_timeline_snapshot(self) -> Optional[SnapshotManifest]:
        sel = self.timeline_tree.selection()
        if not sel:
            return None
        return self._snapshot_by_id.get(sel[0])

    def _on_timeline_select(self, _event: tk.Event) -> None:
        snap = self._get_selected_timeline_snapshot()
        has_sel = snap is not None
        self.btn_restore_full.configure(state=tk.NORMAL if has_sel else tk.DISABLED)
        self.btn_inspect_files.configure(state=tk.NORMAL if has_sel else tk.DISABLED)
        self._load_snapshot_into_browser(snap)

    def _handle_inspect_files(self) -> None:
        snap = self._get_selected_timeline_snapshot()
        if snap is not None:
            self._load_snapshot_into_browser(snap)
            self.notebook.select(1)

    def _handle_restore_full(self) -> None:
        snap = self._get_selected_timeline_snapshot()
        if snap is not None:
            self._on_restore_full(snap)

    def _load_snapshot_into_browser(self, snapshot: Optional[SnapshotManifest]) -> None:
        self._active_snapshot = snapshot
        self._active_files = list(snapshot.files) if snapshot else []
        if snapshot is None:
            self.browser_snap_var.set("Snapshot: None selected")
        else:
            ts = snapshot.created_at[:19].replace("T", " ")
            self.browser_snap_var.set(f"Snapshot: {snapshot.snapshot_id}  ({ts} UTC)")
        self._render_file_browser_rows()

    def _render_file_browser_rows(self) -> None:
        for item in self.files_tree.get_children():
            self.files_tree.delete(item)

        query = self.file_search_var.get().strip().lower()
        shown = 0
        for entry in self._active_files:
            if query and query not in entry.relative_path.lower():
                continue
            self.files_tree.insert(
                "",
                tk.END,
                iid=entry.relative_path,
                values=(
                    entry.relative_path,
                    format_bytes(entry.size_bytes),
                    format_bytes(entry.compressed_bytes),
                    entry.sha256[:16],
                ),
            )
            shown += 1

        self.file_count_var.set(f"{shown} / {len(self._active_files)} files")
        self.btn_restore_file.configure(state=tk.DISABLED)

    def _on_file_select(self, _event: tk.Event) -> None:
        has_sel = bool(self.files_tree.selection()) and self._active_snapshot is not None
        self.btn_restore_file.configure(state=tk.NORMAL if has_sel else tk.DISABLED)

    def _handle_restore_file(self) -> None:
        if self._active_snapshot is None:
            return
        sel = self.files_tree.selection()
        if not sel:
            return
        self._on_restore_file(self._active_snapshot, sel[0])

    def _refresh_diff_files(self) -> None:
        older = self._snapshot_by_id.get(self.diff_older_var.get())
        newer = self._snapshot_by_id.get(self.diff_newer_var.get())
        paths: set[str] = set()
        if older:
            paths.update(f.relative_path for f in older.files)
        if newer:
            paths.update(f.relative_path for f in newer.files)

        sorted_paths = sorted(paths)
        self.diff_file_combo.configure(values=sorted_paths)
        if sorted_paths:
            if self.diff_file_var.get() not in sorted_paths:
                self.diff_file_var.set(sorted_paths[0])
            self.run_diff()
        else:
            self.diff_file_var.set("")
            self.render_diff_text("No files available to diff.")

    def run_diff(self) -> None:
        older = self._snapshot_by_id.get(self.diff_older_var.get())
        newer = self._snapshot_by_id.get(self.diff_newer_var.get())
        rel_path = self.diff_file_var.get().strip()
        if not older or not newer or not rel_path:
            self.render_diff_text("Select an Older snapshot, Newer snapshot, and File Path.")
            return
        diff_output = self._on_compute_diff(older, newer, rel_path)
        self.render_diff_text(diff_output)
