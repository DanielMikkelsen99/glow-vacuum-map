"""2D PNG of the map (for the image entity, notifications and other cards)."""

from __future__ import annotations

import io
import math

from PIL import Image, ImageDraw, ImageFont

from .mapdata import C_FLOOR, C_ROOM0, C_WALL, VacuumMap

FLOOR = (226, 230, 238, 255)
WALL = (58, 64, 80, 255)


_ASCII = str.maketrans({"æ": "ae", "ø": "oe", "å": "aa", "Æ": "Ae", "Ø": "Oe", "Å": "Aa"})
_FONTS = (
    "DejaVuSans.ttf",
    "/usr/share/fonts/dejavu/DejaVuSans.ttf",
    "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
    "/usr/share/fonts/ttf-dejavu/DejaVuSans.ttf",
    "LiberationSans-Regular.ttf",
    "Arial.ttf",
)


def _font(size: int):
    """A TrueType font with æøå if the system has one; else Pillow's own (ASCII only)."""
    for f in _FONTS:
        try:
            return ImageFont.truetype(f, size), True
        except OSError:
            continue
    try:
        return ImageFont.load_default(size=size), False
    except TypeError:  # Pillow < 10.1
        return ImageFont.load_default(), False


def _soft(rgb: tuple[int, int, int], k: float = 0.55) -> tuple[int, int, int, int]:
    return tuple(int(c + (255 - c) * k) for c in rgb) + (255,)


def render_png(m: VacuumMap, scale: int = 4, rotate: int = 0, show_names: bool = True, dark: bool = False) -> bytes:
    x0, y0, x1, y1 = m.content_bbox()
    w, h = x1 - x0, y1 - y0
    lut = [(0, 0, 0, 0)] * 256
    lut[C_FLOOR] = (52, 58, 72, 255) if dark else FLOOR
    lut[C_WALL] = (205, 212, 226, 255) if dark else WALL
    for r in m.rooms:
        lut[C_ROOM0 + r.index] = tuple(int(c * 0.55) for c in r.color) + (255,) if dark else _soft(r.color)
    img = Image.new("RGBA", (w, h))
    px = []
    cl = m.classes
    for y in range(y1 - 1, y0 - 1, -1):  # image top = highest y
        row = cl[y * m.width + x0 : y * m.width + x1]
        px.extend(lut[v] for v in row)
    img.putdata(px)
    img = img.resize((w * scale, h * scale), Image.Resampling.NEAREST)
    d = ImageDraw.Draw(img, "RGBA")

    def to_px(x: float, y: float) -> tuple[float, float]:
        cx, cy = m.mm_to_cell(x, y)
        return (cx - x0) * scale, (y1 - cy) * scale

    for poly, col in [(p, (255, 59, 48, 70)) for p in m.no_go] + [(p, (90, 140, 255, 60)) for p in m.no_mop]:
        pts = [to_px(poly[i], poly[i + 1]) for i in range(0, 8, 2)]
        d.polygon(pts, fill=col, outline=col[:3] + (200,))
    for wl in m.walls:
        d.line([to_px(wl[0], wl[1]), to_px(wl[2], wl[3])], fill=(255, 59, 48, 230), width=max(2, scale))
    if len(m.path) > 1:
        d.line([to_px(*p) for p in m.path], fill=(255, 255, 255, 200) if dark else (70, 100, 160, 170),
               width=max(1, scale // 2), joint="curve")
    if m.charger:
        cx, cy = to_px(m.charger["x"], m.charger["y"])
        r = scale * 2.2
        d.ellipse([cx - r, cy - r, cx + r, cy + r], fill=(52, 199, 89, 255), outline=(255, 255, 255, 255), width=2)
    if m.robot:
        cx, cy = to_px(m.robot["x"], m.robot["y"])
        r = scale * 3.2
        d.ellipse([cx - r, cy - r, cx + r, cy + r], fill=(255, 255, 255, 255), outline=(40, 120, 255, 255), width=max(2, scale // 2))
        a = math.radians(m.robot.get("a") or 0)
        d.line([(cx, cy), (cx + math.cos(a) * r, cy - math.sin(a) * r)], fill=(40, 120, 255, 255), width=max(2, scale // 2))
    if show_names:
        font, full = _font(max(11, scale * 3))
        for r in m.rooms:
            lx, ly = r.label or r.center
            tx, ty = to_px(lx, ly)
            name = r.name if full else r.name.translate(_ASCII)
            d.text((tx, ty), name, fill=(255, 255, 255, 235) if dark else (30, 36, 50, 235), font=font, anchor="mm")
    if rotate in (90, 180, 270):
        img = img.rotate(-rotate, expand=True)
    buf = io.BytesIO()
    img.save(buf, format="PNG", optimize=True)
    return buf.getvalue()


def placeholder_png(text: str = "Intet kort endnu") -> bytes:
    img = Image.new("RGBA", (480, 270), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    d.rounded_rectangle([8, 8, 472, 262], 18, outline=(150, 160, 180, 255), width=3)
    d.text((240, 135), text, fill=(120, 130, 150, 255), anchor="mm")
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()


__all__ = ["render_png", "placeholder_png"]
