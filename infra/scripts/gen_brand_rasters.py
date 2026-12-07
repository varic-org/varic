#!/usr/bin/env python3
"""Recolour the committed brand rasters to the brand colour, in place.

WHY A SCRIPT. The logo, the favicons and the app icons are raster artwork with no vector
behind them (only the extension's icons are drawn from one: gen_extension_icons.py). The
brand is flat indigo -- packages/ui's `brand.solid`: #5E5CE6 on a light ground, #7D7AFF on a
dark one -- and the artwork was teal. This repaints the mark and nothing else: every pixel
keeps its alpha, so the edges stay as they were drawn and nothing moves.

Two kinds of file (the app, tray and extension icons are drawn from the vector instead:
gen_desktop_icon.py, gen_extension_icons.py):

  logo    the mark and the wordmark side by side. Columns up to MARK_RIGHT are the mark (the
          two are separated by empty columns); the wordmark is left as it is. A four-point
          sparkle bottom right of the wordmark -- an image generator's stamp, not artwork --
          is cleared.
  mark    the mark alone on transparency: every pixel takes the colour.

Usage:  python infra/scripts/gen_brand_rasters.py [--check]      (needs Pillow)

    --check  exit non-zero if any of the files still holds teal, or a mark that is not the
             brand colour. Writes nothing.
"""

from __future__ import annotations

import io
import sys
from pathlib import Path

from PIL import Image

ROOT = Path(__file__).resolve().parents[2]

ON_LIGHT = (0x5E, 0x5C, 0xE6)
ON_DARK = (0x7D, 0x7A, 0xFF)

MARK_RIGHT = 169
SPARKLE = (338, 86, 357, 102)  # left, top, right, bottom (exclusive)

WEB = ('apps/frontend/public', 'apps/control-panel/public')
LOGOS = [(f'{d}/{name}', colour) for d in WEB for name, colour in (('varic-logo.png', ON_LIGHT), ('varic-logo-dark.png', ON_DARK))]  # fmt: skip
MARKS = [(f'{d}/{name}', ON_LIGHT) for d in WEB for name in ('favicon-16.png', 'favicon-32.png', 'apple-touch-icon.png')]  # fmt: skip
MARKS.append(('apps/desktop/distribution/varic-mark.png', ON_DARK))  # its pages are dark
ICOS = [(f'{d}/favicon.ico', ON_LIGHT) for d in WEB]


def pixels(im: Image.Image) -> list[tuple[int, ...]]:
    raw = im.tobytes()
    return [tuple(raw[i : i + 4]) for i in range(0, len(raw), 4)]


def is_teal(px) -> bool:
    r, g, b, a = px
    return a > 32 and g - r > 40 and b - r > 40


def paint(im: Image.Image, colour, box=None) -> Image.Image:
    """`colour` over every pixel of `box` (default: all of it), alpha untouched."""
    im = im.convert('RGBA')
    flat = Image.new('RGBA', im.size, colour + (0,))
    flat.putalpha(im.getchannel('A'))
    out = im.copy()
    out.paste(flat.crop(box) if box else flat, box or (0, 0))
    return out


def logo(im: Image.Image, colour) -> Image.Image:
    out = paint(im, colour, (0, 0, MARK_RIGHT, im.height))
    out.paste((0, 0, 0, 0), SPARKLE)
    return out


def ico_frames(path: Path) -> list[Image.Image]:
    ico = Image.open(path)
    return [ico.ico.getimage(size).convert('RGBA') for size in sorted(ico.info['sizes'])]


def ico_bytes(frames: list[Image.Image]) -> bytes:
    buf = io.BytesIO()
    big = frames[-1]
    big.save(buf, format='ICO', sizes=[f.size for f in frames], append_images=frames[:-1])
    return buf.getvalue()


def stale(im: Image.Image, colour=None, box=None) -> bool:
    """Teal anywhere, or (with `colour`) a visible pixel of `box` that is not `colour`."""
    im = im.convert('RGBA')
    if any(is_teal(p) for p in pixels(im)):
        return True
    if colour is None:
        return False
    return any(p[3] and p[:3] != colour for p in pixels(im.crop(box) if box else im))


def main() -> int:
    check = '--check' in sys.argv[1:]
    bad = []
    for rel, colour in LOGOS:
        path = ROOT / rel
        im = Image.open(path)
        box = (0, 0, MARK_RIGHT, im.height)
        if check:
            if stale(im, colour, box) or im.convert('RGBA').crop(SPARKLE).getextrema()[3][1]:
                bad.append(rel)
        else:
            logo(im, colour).save(path)
    for rel, colour in MARKS:
        path = ROOT / rel
        if check:
            if stale(Image.open(path), colour):
                bad.append(rel)
        else:
            paint(Image.open(path), colour).save(path)
    for rel, colour in ICOS:
        path = ROOT / rel
        frames = ico_frames(path)
        if check:
            if any(stale(f, colour) for f in frames):
                bad.append(rel)
        else:
            path.write_bytes(ico_bytes([paint(f, colour) for f in frames]))
    if check:
        for rel in bad:
            print(f'{rel}: not in the brand colour', file=sys.stderr)
        if bad:
            print('\nre-run: python infra/scripts/gen_brand_rasters.py', file=sys.stderr)
        return 1 if bad else 0
    print(f'recoloured {len(LOGOS) + len(MARKS) + len(ICOS)} files')
    return 0


if __name__ == '__main__':
    sys.exit(main())
