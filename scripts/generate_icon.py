"""Programmatic multi-resolution Windows .ico generator for Local Backup Daemon.

Draws a Deep Vault-Charcoal (#111318), Burnished Brass (#D4A853), and Azure (#38BDF8)
vault-shield & rolling-clock badge icon at 256x256 and exports multi-resolution .ico.
"""

from __future__ import annotations

import math
from pathlib import Path
from PIL import Image, ImageDraw


BG_CHARCOAL = (17, 19, 24, 255)      # #111318
PANEL_DARK = (26, 30, 38, 255)       # #1A1E26
BORDER_SLATE = (42, 49, 61, 255)     # #2A313D
BRASS = (212, 168, 83, 255)          # #D4A853
BRASS_LIGHT = (238, 203, 126, 255)   # Highlight
AZURE = (56, 189, 248, 255)          # #38BDF8
EMERALD = (16, 185, 129, 255)        # #10B981
TRANSPARENT = (0, 0, 0, 0)


def render_vault_icon(size: int = 256) -> Image.Image:
    """Render a high-resolution supersampled vault-shield & rolling-clock icon."""
    scale = 4
    canvas_size = size * scale
    img = Image.new("RGBA", (canvas_size, canvas_size), TRANSPARENT)
    draw = ImageDraw.Draw(img)

    pad = int(canvas_size * 0.06)
    radius = int(canvas_size * 0.20)

    # Rounded dark vault-charcoal base plate with subtle slate rim
    draw.rounded_rectangle(
        [pad, pad, canvas_size - pad, canvas_size - pad],
        radius=radius,
        fill=BG_CHARCOAL,
        outline=BORDER_SLATE,
        width=max(2, int(canvas_size * 0.022)),
    )

    cx = canvas_size / 2.0
    cy = canvas_size / 2.0

    # Vault shield polygon in Burnished Brass
    shield_outer = [
        (cx, canvas_size * 0.14),
        (canvas_size * 0.80, canvas_size * 0.26),
        (canvas_size * 0.77, canvas_size * 0.59),
        (cx, canvas_size * 0.87),
        (canvas_size * 0.23, canvas_size * 0.59),
        (canvas_size * 0.20, canvas_size * 0.26),
    ]
    draw.polygon(shield_outer, fill=BRASS)

    # Inner dark vault core
    shield_inner = [
        (cx, canvas_size * 0.20),
        (canvas_size * 0.74, canvas_size * 0.30),
        (canvas_size * 0.71, canvas_size * 0.57),
        (cx, canvas_size * 0.81),
        (canvas_size * 0.29, canvas_size * 0.57),
        (canvas_size * 0.26, canvas_size * 0.30),
    ]
    draw.polygon(shield_inner, fill=PANEL_DARK)

    # Rolling-clock / versioning arc in Azure
    arc_r = canvas_size * 0.19
    arc_bbox = [cx - arc_r, cy - arc_r + canvas_size * 0.01, cx + arc_r, cy + arc_r + canvas_size * 0.01]
    arc_width = max(4, int(canvas_size * 0.042))
    draw.arc(arc_bbox, start=210, end=125, fill=AZURE, width=arc_width)

    # Arrowhead at the counter-clockwise end of the rolling arc (around 210 degrees)
    angle_rad = math.radians(210)
    tip_x = cx + arc_r * math.cos(angle_rad)
    tip_y = (cy + canvas_size * 0.01) + arc_r * math.sin(angle_rad)
    arrow_size = canvas_size * 0.065
    arrow_pts = [
        (tip_x - arrow_size * 0.15, tip_y + arrow_size * 0.55),
        (tip_x - arrow_size * 0.75, tip_y - arrow_size * 0.25),
        (tip_x + arrow_size * 0.45, tip_y - arrow_size * 0.45),
    ]
    draw.polygon(arrow_pts, fill=AZURE)

    # Clock hands inside the vault dial in bright Burnished Brass
    hand_width = max(3, int(canvas_size * 0.032))
    dial_cy = cy + canvas_size * 0.01
    draw.line(
        [(cx, dial_cy), (cx, dial_cy - arc_r * 0.58)],
        fill=BRASS_LIGHT,
        width=hand_width,
    )
    draw.line(
        [(cx, dial_cy), (cx + arc_r * 0.48, dial_cy + arc_r * 0.22)],
        fill=BRASS_LIGHT,
        width=hand_width,
    )

    # Center vault hub dot in Emerald (integrity badge)
    hub_r = canvas_size * 0.038
    draw.ellipse(
        [cx - hub_r, dial_cy - hub_r, cx + hub_r, dial_cy + hub_r],
        fill=EMERALD,
        outline=BG_CHARCOAL,
        width=max(1, int(canvas_size * 0.01)),
    )

    return img.resize((size, size), Image.Resampling.LANCZOS)


def generate_icon(output_path: Path | None = None) -> Path:
    """Generate multi-resolution app_icon.ico and return its path."""
    project_root = Path(__file__).resolve().parent.parent
    target = output_path or (project_root / "assets" / "app_icon.ico")
    target.parent.mkdir(parents=True, exist_ok=True)

    base_256 = render_vault_icon(256)
    sizes = [(16, 16), (32, 32), (48, 48), (256, 256)]
    base_256.save(target, format="ICO", sizes=sizes)
    return target


if __name__ == "__main__":
    out = generate_icon()
    print(f"Generated icon: {out} ({out.stat().st_size} bytes)")
