#!/usr/bin/env python3
"""Recolour the committed brand rasters to the brand colour, in place.

WHY A SCRIPT. The logo, the favicons and the app icons are raster artwork with no vector
behind them (only the extension's icons are drawn from one: gen_extension_icons.py). The
brand is flat indigo -- packages/ui's `brand.solid`: #5E5CE6 on a light ground, #7D7AFF on a
dark one -- and the artwork was teal. This repaints the mark and nothing else: every pixel
keeps its alpha, so the edges stay as they were drawn and nothing moves.

Three kinds of file:

  logo    the mark and the wordmark side by side. Columns up to MARK_RIGHT are the mark (the
          two are separated by empty columns); the wordmark is left as it is. A four-point
          sparkle bottom right of the wordmark -- an image generator's stamp, not artwork --
          is cleared.
  mark    the mark alone on transparency: every pixel takes the colour.
  tile    the mark on the navy app-icon tile, opaque. Each pixel is read as navy mixed with
          the mark's own teal at that column, and redrawn as navy mixed with the brand in
          the same proportion. A tile with no teal left in it is left alone, so a second
          run changes nothing.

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
NAVY = (0x0B, 0x22, 0x39)
# The mark's old gradient, left to right, as gen_extension_icons.py measured it off the icon.
TEAL_FROM = (0x33, 0x6F, 0x82)
TEAL_TO = (0x32, 0xB8, 0xB1)

MARK_RIGHT = 169
SPARKLE = (338, 86, 357, 102)  # left, top, right, bottom (exclusive)

WEB = ('apps/frontend/public', 'apps/control-panel/public')
LOGOS = [(f'{d}/{name}', colour) for d in WEB for name, colour in (('varic-logo.png', ON_LIGHT), ('varic-logo-dark.png', ON_DARK))]  # fmt: skip
MARKS = [(f'{d}/{name}', ON_LIGHT) for d in WEB for name in ('favicon-16.png', 'favicon-32.png', 'apple-touch-icon.png')]  # fmt: skip
MARKS.append(('apps/desktop/distribution/varic-mark.png', ON_DARK))  # its pages are dark
ICOS = [(f'{d}/favicon.ico', ON_LIGHT) for d in WEB]
TILES = ['apps/desktop/build/icon.png', 'apps/desktop/assets/icon.png', 'apps/desktop/assets/tray.png']  # fmt: skip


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


def tile(im: Image.Image) -> Image.Image:
    im = im.convert('RGBA')
    w, _h = im.size
    px = pixels(im)
    at = [divmod(i, w) for i, p in enumerate(px) if is_teal(p)]
    if not at:
        return im
    xs, ys = [x for _y, x in at], [y for y, _x in at]
    left, span = min(xs), max(max(xs) - min(xs), 1)
    top, bottom = min(ys), max(ys)
    out = []
    for i, p in enumerate(px):
        y, x = divmod(i, w)
        # Two pixels of margin take in the mark's soft edge; past that it is the tile.
        if not (left - 2 <= x <= left + span + 2 and top - 2 <= y <= bottom + 2):
            out.append(p)
            continue
        s = min(max((x - left) / span, 0), 1)
        teal = [a + (b - a) * s for a, b in zip(TEAL_FROM, TEAL_TO, strict=True)]
        axis = [t - n for t, n in zip(teal, NAVY, strict=True)]
        share = sum((c - n) * d for c, n, d in zip(p[:3], NAVY, axis, strict=True)) / sum(
            d * d for d in axis
        )
        share = min(max(share, 0), 1)
        if share < 0.04:  # the tile itself: left exactly as it was
            out.append(p)
        else:
            out.append(
                tuple(round(n + (c - n) * share) for n, c in zip(NAVY, ON_DARK, strict=True))
                + (p[3],)
            )
    done = Image.new('RGBA', im.size)
    done.putdata(out)
    return done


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
    for rel in TILES:
        path = ROOT / rel
        if check:
            if stale(Image.open(path)):
                bad.append(rel)
        else:
            tile(Image.open(path)).save(path)
    if check:
        for rel in bad:
            print(f'{rel}: not in the brand colour', file=sys.stderr)
        if bad:
            print('\nre-run: python infra/scripts/gen_brand_rasters.py', file=sys.stderr)
        return 1 if bad else 0
    print(f'recoloured {len(LOGOS) + len(MARKS) + len(ICOS) + len(TILES)} files')
    return 0


if __name__ == '__main__':
    sys.exit(main())
