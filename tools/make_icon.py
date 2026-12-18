"""Draw the HomeHub icon at every Windows icon size and pack it into an .ico.

Usage: python tools/make_icon.py homehub/web/homehub.ico preview.png   (needs cairocffi and Pillow)
"""
import io
import math
import sys

import cairocffi as cairo
from PIL import Image

AMBER_TOP = (1.00, 0.76, 0.33)
AMBER_BOT = (0.96, 0.56, 0.16)
DARK = (0.08, 0.09, 0.12)
DARK2 = (0.13, 0.15, 0.20)


def rounded_rect(cr, x, y, w, h, r):
    cr.new_sub_path()
    cr.arc(x + w - r, y + r, r, -math.pi / 2, 0)
    cr.arc(x + w - r, y + h - r, r, 0, math.pi / 2)
    cr.arc(x + r, y + h - r, r, math.pi / 2, math.pi)
    cr.arc(x + r, y + r, r, math.pi, 3 * math.pi / 2)
    cr.close_path()


def house_path(cr, s, small, dy=0.0):
    # roof peak, eaves and walls in a 0..1 space scaled by s
    cx = 0.5 * s
    top = ((0.17 if small else 0.18) + dy) * s
    eave_y = (0.47 + dy) * s
    roof_w = (0.40 if small else 0.38) * s
    wall_w = (0.29 if small else 0.28) * s
    bottom = ((0.83 if small else 0.82) + dy * 0.6) * s
    cr.move_to(cx, top)
    cr.line_to(cx + roof_w, eave_y)
    cr.line_to(cx + wall_w, eave_y)
    cr.line_to(cx + wall_w, bottom)
    cr.line_to(cx - wall_w, bottom)
    cr.line_to(cx - wall_w, eave_y)
    cr.line_to(cx - roof_w, eave_y)
    cr.close_path()


def draw(size):
    s = size
    small = size <= 24
    surf = cairo.ImageSurface(cairo.FORMAT_ARGB32, s, s)
    cr = cairo.Context(surf)
    cr.set_antialias(cairo.ANTIALIAS_BEST)

    # tile: dark rounded square with a subtle top highlight
    pad = 0 if small else s * 0.03
    rad = s * (0.20 if small else 0.22)
    rounded_rect(cr, pad, pad, s - 2 * pad, s - 2 * pad, rad)
    g = cairo.LinearGradient(0, 0, 0, s)
    g.add_color_stop_rgb(0, *DARK2)
    g.add_color_stop_rgb(1, *DARK)
    cr.set_source(g)
    cr.fill_preserve()
    if not small:
        cr.set_source_rgba(1, 1, 1, 0.07)
        cr.set_line_width(max(1, s * 0.012))
        cr.stroke()
    else:
        cr.new_path()

    # soft amber glow behind the house
    if s >= 48:
        glow = cairo.RadialGradient(s * 0.5, s * 0.55, 0, s * 0.5, s * 0.55, s * 0.48)
        glow.add_color_stop_rgba(0, *AMBER_BOT, 0.30)
        glow.add_color_stop_rgba(1, *AMBER_BOT, 0.0)
        cr.set_source(glow)
        cr.paint()

    dy = 0.07 if s >= 64 else 0.0
    # amber house
    house_path(cr, s, small, dy)
    hg = cairo.LinearGradient(0, s * 0.18, 0, s * 0.82)
    hg.add_color_stop_rgb(0, *AMBER_TOP)
    hg.add_color_stop_rgb(1, *AMBER_BOT)
    cr.set_source(hg)
    cr.fill()

    # camera lens in the middle of the house
    lx, ly = s * 0.5, s * (0.625 + dy * 0.8)
    lens_r = s * (0.14 if small else 0.125)
    cr.arc(lx, ly, lens_r, 0, 2 * math.pi)
    cr.set_source_rgb(*DARK)
    cr.fill()
    if s >= 32:
        # lens ring + glint
        cr.arc(lx, ly, lens_r * 0.62, 0, 2 * math.pi)
        cr.set_source_rgb(*DARK2)
        cr.fill()
        cr.arc(lx, ly, lens_r * 0.62, 0, 2 * math.pi)
        cr.set_source_rgba(*AMBER_TOP, 0.55)
        cr.set_line_width(max(1, s * 0.012))
        cr.stroke()
        cr.arc(lx, ly, lens_r * 0.30, 0, 2 * math.pi)
        cr.set_source_rgb(*AMBER_TOP)
        cr.fill()
        cr.arc(lx - lens_r * 0.32, ly - lens_r * 0.32, lens_r * 0.14, 0, 2 * math.pi)
        cr.set_source_rgba(1, 1, 1, 0.85)
        cr.fill()
    else:
        cr.arc(lx, ly, lens_r * 0.42, 0, 2 * math.pi)
        cr.set_source_rgb(*AMBER_TOP)
        cr.fill()

    # little "smart" signal arcs above the roof peak (large sizes only)
    if s >= 64:
        cr.set_source_rgba(*AMBER_TOP, 0.9)
        cr.set_line_cap(cairo.LINE_CAP_ROUND)
        cr.set_line_width(s * 0.028)
        px, py = s * 0.5, s * (0.18 + dy) - s * 0.02
        for r in (0.07, 0.13):
            cr.arc(px, py, s * r, math.radians(225), math.radians(315))
            cr.stroke()

    buf = io.BytesIO()
    surf.write_to_png(buf)
    buf.seek(0)
    return Image.open(buf).convert("RGBA")


if __name__ == "__main__":
    out_ico, out_png = sys.argv[1], sys.argv[2]
    sizes = [16, 20, 24, 32, 40, 48, 64, 128, 256]
    imgs = {n: draw(n) for n in sizes}
    imgs[256].save(out_ico, format="ICO", sizes=[(n, n) for n in sizes],
                   append_images=[imgs[n] for n in sizes if n != 256])
    # preview strip
    strip = Image.new("RGBA", (sum(sizes) + 20 * len(sizes) + 20, 296), (30, 30, 36, 255))
    x = 20
    for n in sizes:
        strip.paste(imgs[n], (x, 20 + 256 - n), imgs[n])
        x += n + 20
    strip.save(out_png)
