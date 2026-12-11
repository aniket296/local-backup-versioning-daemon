"""Deep Vault-Charcoal & Burnished Brass-Azure ttk theme and typography definitions."""

from __future__ import annotations

import sys
import tkinter as tk
from pathlib import Path
from tkinter import ttk


COLORS: dict[str, str] = {
    "bg_canvas": "#111318",       # Deep Vault-Charcoal Canvas
    "bg_surface": "#1A1E26",      # Elevated Panel / Card Surface
    "bg_surface_alt": "#222733",  # Hover / Active Surface
    "border": "#2A313D",          # Precision Border / Divider
    "accent_brass": "#D4A853",    # Primary Brand Accent / Vault Actions
    "accent_brass_hover": "#E2BA6A",
    "accent_azure": "#38BDF8",    # Secondary Accent / Watcher & Sync Activity
    "accent_emerald": "#10B981",  # Verified Integrity / Restored Badge
    "accent_crimson": "#EF4444",  # Corruption / Error / Pruned Alert Badge
    "accent_amber": "#F59E0B",    # Paused / Warning Badge
    "text_primary": "#F3F4F6",    # Primary Text
    "text_muted": "#9CA3AF",      # Muted Text
    "text_dark": "#111318",       # Dark text on bright accent buttons
    "diff_add_bg": "#112922",
    "diff_del_bg": "#2D1519",
    "diff_hunk_bg": "#142433",
}

FONTS: dict[str, tuple[str, int, str] | tuple[str, int]] = {
    "title": ("Segoe UI", 14, "bold"),
    "heading": ("Segoe UI", 11, "bold"),
    "body": ("Segoe UI", 10),
    "body_bold": ("Segoe UI", 10, "bold"),
    "small": ("Segoe UI", 9),
    "small_bold": ("Segoe UI", 9, "bold"),
    "kpi_value": ("Segoe UI", 16, "bold"),
    "kpi_label": ("Segoe UI", 9, "bold"),
    "mono": ("Consolas", 10),
    "mono_small": ("Consolas", 9),
}


def resolve_asset_path(relative_asset: str) -> Path:
    """Resolve an asset path cleanly in both source and PyInstaller frozen modes."""
    base = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent.parent.parent))
    return base / relative_asset


def format_bytes(num_bytes: int | float) -> str:
    """Format a byte count into human-readable units (B, KB, MB, GB)."""
    value = float(max(0, num_bytes))
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if value < 1024.0 or unit == "TB":
            if unit == "B":
                return f"{int(value)} B"
            return f"{value:.1f} {unit}"
        value /= 1024.0
    return f"{int(num_bytes)} B"


def apply_vault_theme(root: tk.Tk) -> ttk.Style:
    """Apply the Deep Vault-Charcoal & Burnished Brass-Azure theme to the Tk root."""
    root.configure(bg=COLORS["bg_canvas"])
    style = ttk.Style(root)
    style.theme_use("clam")

    # Base widget styling
    style.configure(
        ".",
        background=COLORS["bg_canvas"],
        foreground=COLORS["text_primary"],
        font=FONTS["body"],
        bordercolor=COLORS["border"],
        darkcolor=COLORS["bg_canvas"],
        lightcolor=COLORS["bg_surface"],
        troughcolor=COLORS["bg_canvas"],
        focuscolor=COLORS["accent_brass"],
    )

    style.configure("TFrame", background=COLORS["bg_canvas"])
    style.configure("Surface.TFrame", background=COLORS["bg_surface"])
    style.configure(
        "Card.TFrame",
        background=COLORS["bg_surface"],
        borderwidth=1,
        relief="solid",
    )
    style.configure("Toolbar.TFrame", background=COLORS["bg_surface"])
    style.configure("StatusBar.TFrame", background=COLORS["bg_surface"])

    # Labels
    style.configure("TLabel", background=COLORS["bg_canvas"], foreground=COLORS["text_primary"])
    style.configure(
        "Surface.TLabel",
        background=COLORS["bg_surface"],
        foreground=COLORS["text_primary"],
    )
    style.configure(
        "Muted.TLabel",
        background=COLORS["bg_surface"],
        foreground=COLORS["text_muted"],
        font=FONTS["small"],
    )
    style.configure(
        "CanvasMuted.TLabel",
        background=COLORS["bg_canvas"],
        foreground=COLORS["text_muted"],
        font=FONTS["small"],
    )
    style.configure(
        "Heading.TLabel",
        background=COLORS["bg_surface"],
        foreground=COLORS["text_primary"],
        font=FONTS["heading"],
    )
    style.configure(
        "BrandTitle.TLabel",
        background=COLORS["bg_surface"],
        foreground=COLORS["accent_brass"],
        font=FONTS["title"],
    )
    style.configure(
        "KpiLabel.TLabel",
        background=COLORS["bg_surface"],
        foreground=COLORS["text_muted"],
        font=FONTS["kpi_label"],
    )
    style.configure(
        "KpiValue.TLabel",
        background=COLORS["bg_surface"],
        foreground=COLORS["text_primary"],
        font=FONTS["kpi_value"],
    )

    # Buttons
    style.configure(
        "TButton",
        background=COLORS["bg_surface_alt"],
        foreground=COLORS["text_primary"],
        bordercolor=COLORS["border"],
        borderwidth=1,
        focusthickness=1,
        padding=(10, 6),
        font=FONTS["small_bold"],
    )
    style.map(
        "TButton",
        background=[("active", COLORS["border"]), ("disabled", COLORS["bg_canvas"])],
        foreground=[("disabled", COLORS["text_muted"])],
    )

    style.configure(
        "Brass.TButton",
        background=COLORS["accent_brass"],
        foreground=COLORS["text_dark"],
        bordercolor=COLORS["accent_brass"],
        borderwidth=1,
        padding=(12, 6),
        font=FONTS["small_bold"],
    )
    style.map(
        "Brass.TButton",
        background=[
            ("active", COLORS["accent_brass_hover"]),
            ("disabled", COLORS["border"]),
        ],
        foreground=[("disabled", COLORS["text_muted"])],
    )

    style.configure(
        "Azure.TButton",
        background="#16324A",
        foreground=COLORS["accent_azure"],
        bordercolor=COLORS["accent_azure"],
        borderwidth=1,
        padding=(10, 6),
        font=FONTS["small_bold"],
    )
    style.map(
        "Azure.TButton",
        background=[("active", "#1E4261")],
    )

    style.configure(
        "Danger.TButton",
        background="#38181D",
        foreground=COLORS["accent_crimson"],
        bordercolor=COLORS["accent_crimson"],
        borderwidth=1,
        padding=(10, 6),
        font=FONTS["small_bold"],
    )
    style.map(
        "Danger.TButton",
        background=[("active", "#4E2027")],
    )

    # Inputs & Comboboxes
    style.configure(
        "TEntry",
        fieldbackground=COLORS["bg_canvas"],
        foreground=COLORS["text_primary"],
        insertcolor=COLORS["accent_brass"],
        bordercolor=COLORS["border"],
        padding=(6, 4),
    )
    style.configure(
        "TCombobox",
        fieldbackground=COLORS["bg_canvas"],
        background=COLORS["bg_surface_alt"],
        foreground=COLORS["text_primary"],
        arrowcolor=COLORS["accent_brass"],
        bordercolor=COLORS["border"],
        padding=(6, 4),
    )
    style.map(
        "TCombobox",
        fieldbackground=[("readonly", COLORS["bg_canvas"])],
        foreground=[("readonly", COLORS["text_primary"])],
    )
    style.configure(
        "TCheckbutton",
        background=COLORS["bg_surface"],
        foreground=COLORS["text_primary"],
    )
    style.map(
        "TCheckbutton",
        background=[("active", COLORS["bg_surface"])],
    )

    # Notebook & Tabs
    style.configure(
        "TNotebook",
        background=COLORS["bg_canvas"],
        borderwidth=0,
        tabmargins=(0, 0, 0, 0),
    )
    style.configure(
        "TNotebook.Tab",
        background=COLORS["bg_surface"],
        foreground=COLORS["text_muted"],
        padding=(14, 8),
        font=FONTS["small_bold"],
        borderwidth=1,
    )
    style.map(
        "TNotebook.Tab",
        background=[
            ("selected", COLORS["bg_surface_alt"]),
            ("active", COLORS["bg_surface_alt"]),
        ],
        foreground=[
            ("selected", COLORS["accent_brass"]),
            ("active", COLORS["text_primary"]),
        ],
    )

    # Treeview
    style.configure(
        "Treeview",
        background=COLORS["bg_canvas"],
        fieldbackground=COLORS["bg_canvas"],
        foreground=COLORS["text_primary"],
        bordercolor=COLORS["border"],
        rowheight=26,
        font=FONTS["mono_small"],
    )
    style.configure(
        "Treeview.Heading",
        background=COLORS["bg_surface_alt"],
        foreground=COLORS["accent_brass"],
        bordercolor=COLORS["border"],
        font=FONTS["small_bold"],
        padding=(6, 6),
    )
    style.map(
        "Treeview",
        background=[("selected", "#263348")],
        foreground=[("selected", COLORS["text_primary"])],
    )
    style.map(
        "Treeview.Heading",
        background=[("active", COLORS["border"])],
    )

    # PanedWindow & Scrollbar
    style.configure("TPanedwindow", background=COLORS["bg_canvas"])
    style.configure("Sash", sashthickness=5, background=COLORS["border"])
    style.configure(
        "Vertical.TScrollbar",
        background=COLORS["bg_surface_alt"],
        troughcolor=COLORS["bg_canvas"],
        bordercolor=COLORS["border"],
        arrowcolor=COLORS["text_muted"],
    )
    style.configure(
        "Horizontal.TScrollbar",
        background=COLORS["bg_surface_alt"],
        troughcolor=COLORS["bg_canvas"],
        bordercolor=COLORS["border"],
        arrowcolor=COLORS["text_muted"],
    )
    style.configure("TSeparator", background=COLORS["border"])

    return style
