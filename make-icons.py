# SPDX-FileCopyrightText: 2026 mpvd
# SPDX-License-Identifier: GPL-3.0-or-later
"""Dishwasher icon: teal square, white dishwasher with a water drop."""
import sys
from PIL import Image, ImageDraw

BG = (0, 131, 143)       # #00838f
FG = (255, 255, 255)
out = sys.argv[1]


def draw(size, scale=1.0):
    S = 2048                                 # draw large, then scale down (anti-aliasing)
    im = Image.new("RGB", (S, S), BG)
    d = ImageDraw.Draw(im)
    c = S / 2
    k = S / 512 * scale                       # units as at 512 px, smaller for the maskable icon
    w = int(32 * k)                           # stroke width
    # housing
    x0, y0, x1, y1 = c - 150 * k, c - 180 * k, c + 150 * k, c + 180 * k
    d.rounded_rectangle([x0, y0, x1, y1], radius=40 * k, outline=FG, width=w)
    # control panel: divider line and two knobs
    yb = y0 + 92 * k
    d.rectangle([x0, yb - w / 2, x1, yb + w / 2], fill=FG)
    for dx in (-80, -20):
        r = 17 * k
        d.ellipse([c + dx * k - r, y0 + 46 * k - r, c + dx * k + r, y0 + 46 * k + r], fill=FG)
    d.rounded_rectangle([c + 40 * k, y0 + 36 * k, c + 100 * k, y0 + 56 * k], radius=10 * k, fill=FG)
    # water drop in the door
    cy, r = c + 62 * k, 52 * k
    d.ellipse([c - r, cy - r, c + r, cy + r], fill=FG)
    d.polygon([(c - r * 0.92, cy - r * 0.38), (c + r * 0.92, cy - r * 0.38), (c, cy - 128 * k)], fill=FG)
    return im.resize((size, size), Image.LANCZOS)


draw(32, 1.12).save(f"{out}/favicon.png")
draw(180).save(f"{out}/icon-180.png")
draw(192).save(f"{out}/icon-192.png")
draw(512).save(f"{out}/icon-512.png")
draw(512, 0.78).save(f"{out}/icon-maskable-512.png")   # symbol inside the safe zone
