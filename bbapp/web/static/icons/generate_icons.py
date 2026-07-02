"""Provenance script: render the VitalForge app icons from the brand mark.

The bolt polygon is the same path the in-app header logo uses (24x24 viewBox),
scaled onto a teal gradient rounded square. Regenerate after a brand change:

    python generate_icons.py

Outputs (committed; the app serves them for the PWA manifest):
    icon-192.png            launcher icon
    icon-512.png            launcher icon / splash source
    icon-maskable-512.png   Android adaptive icon (bolt inside the 80% safe zone)
"""

from __future__ import annotations

from pathlib import Path

from PIL import Image, ImageDraw

# Brand colours (index.html :root) — teal-bright -> teal-deep gradient.
GRAD_TOP = (34, 211, 238)     # #22D3EE
GRAD_BOTTOM = (14, 116, 144)  # #0E7490
BOLT = (255, 255, 255)

# The header logo path "M13 2L4.5 13H11l-1 9 9.5-12.5H13l0-7.5z" as polygon
# points in its 24x24 viewBox.
BOLT_POINTS = [(13, 2), (4.5, 13), (11, 13), (10, 22), (19.5, 9.5), (13, 9.5)]


def _gradient(size: int) -> Image.Image:
    img = Image.new("RGB", (size, size))
    px = img.load()
    for y in range(size):
        t = y / max(size - 1, 1)
        row = tuple(round(a + (b - a) * t) for a, b in zip(GRAD_TOP, GRAD_BOTTOM))
        for x in range(size):
            px[x, y] = row
    return img


def _rounded_mask(size: int, radius: int) -> Image.Image:
    mask = Image.new("L", (size, size), 0)
    ImageDraw.Draw(mask).rounded_rectangle([0, 0, size - 1, size - 1], radius, fill=255)
    return mask


def _draw_bolt(img: Image.Image, box_frac: float) -> None:
    """Draw the bolt centred, scaled to `box_frac` of the icon (4x supersampled
    for clean edges — Pillow polygons don't antialias)."""
    size = img.size[0]
    ss = 4
    layer = Image.new("RGBA", (size * ss, size * ss), (0, 0, 0, 0))
    scale = size * ss * box_frac / 24.0
    off = (size * ss - 24 * scale) / 2.0
    pts = [(x * scale + off, y * scale + off) for x, y in BOLT_POINTS]
    ImageDraw.Draw(layer).polygon(pts, fill=BOLT + (255,))
    img.paste(BOLT, (0, 0), layer.resize((size, size), Image.LANCZOS))


def make_icon(size: int, maskable: bool) -> Image.Image:
    base = _gradient(size)
    # Maskable icons are masked by the OS (circle/squircle), so the square fills
    # edge-to-edge and the bolt stays inside the 80% safe zone; regular icons
    # get our own rounded corners.
    if maskable:
        icon = base
        _draw_bolt(icon, 0.62)
    else:
        icon = Image.new("RGBA", (size, size), (0, 0, 0, 0))
        icon.paste(base, (0, 0), _rounded_mask(size, round(size * 0.22)))
        _draw_bolt(icon, 0.70)
    return icon


def main() -> None:
    here = Path(__file__).parent
    for name, size, maskable in [
        ("icon-192.png", 192, False),
        ("icon-512.png", 512, False),
        ("icon-maskable-512.png", 512, True),
    ]:
        make_icon(size, maskable).save(here / name)
        print(f"wrote {name}")


if __name__ == "__main__":
    main()
