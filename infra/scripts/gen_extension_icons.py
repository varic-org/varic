#!/usr/bin/env python3
"""Render apps/extension/icons/*.png from the committed brand vector.

WHY A SCRIPT AND NOT FOUR COMMITTED BLOBS NOBODY CAN REDRAW. The mark's vector source
(packages/ui/src/assets/brand/varic-mark.svg) is the only place the shape is defined; four
hand-exported PNGs would be four copies of it that drift the day the brand does, with no way
to tell which one is stale. Running this reproduces every byte from the vector.

WHY THE GRADIENT IS DROPPED BELOW 48px. The mark's brand gradient runs #336F82 -> #32B8B1.
Against the #0B2239 tile the dark end measures 2.87:1 -- under the 3:1 WCAG 1.4.11 sets for a
meaningful graphic -- and across the ~12px of glyph inside a 16px icon the gradient is
invisible anyway, so it buys nothing and costs legibility. Flat #32B8B1 on the tile is 6.63:1.
At 48px and above there is room for the gradient to read, so it stays.

Rendered through headless Chromium rather than a rasteriser library: Chromium is what actually
draws these in the toolbar, so the antialiasing on the tile's corners and on a 12px glyph is
the browser's own rather than an approximation of it.

Usage:  python infra/scripts/gen_extension_icons.py [--check]

    --check  re-render into a temp dir and diff against what is committed, exiting non-zero on
             any drift. This is what CI runs; it is the thing that makes the PNGs derived
             files rather than binaries on trust.
"""

from __future__ import annotations

import argparse
import filecmp
import re
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
VECTOR = ROOT / 'packages/ui/src/assets/brand/varic-mark.svg'
OUT_DIR = ROOT / 'apps/extension/icons'

# The tile, taken from the desktop app icon (apps/desktop/build/icon.png) so the toolbar
# button, the dock icon and the panel header are the same object at three sizes.
NAVY = '#0B2239'
TEAL_FLAT = '#32B8B1'
TEAL_DARK = '#336F82'
# 22.3% of the edge -- measured off the desktop icon's corner radius, expressed as a ratio so
# every size gets the same silhouette instead of a radius that looks right at one of them.
RADIUS_RATIO = 0.223

# Chrome asks for these four: 16 is the toolbar at 1x, 32 the same at 2x, 48 the extensions
# manager, 128 the Web Store listing. Anything Chrome wants and does not find here it scales
# itself, badly, so the set is exhaustive rather than convenient.
SIZES = (16, 32, 48, 128)
GRADIENT_FROM = 48


def mark_path() -> str:
    """The single evenodd path out of the vector, with its fill attribute stripped.

    The vector fills with `currentColor` so its web consumers can theme it; here the fill is
    set per size (flat or gradient), and a `fill` on the path itself would win over both.
    """
    svg = VECTOR.read_text(encoding='utf-8')
    match = re.search(r'\sd="([^"]+)"', svg)
    if match is None:
        raise SystemExit(f'no path data found in {VECTOR}')
    return match.group(1)


def page(size: int, path_d: str) -> str:
    """One icon as a standalone document sized exactly to the icon."""
    gradient = size >= GRADIENT_FROM
    paint = 'url(#g)' if gradient else TEAL_FLAT
    defs = (
        f'<defs><linearGradient id="g" x1="0" y1="0" x2="1" y2="0">'
        f'<stop offset="0" stop-color="{TEAL_DARK}"/>'
        f'<stop offset="1" stop-color="{TEAL_FLAT}"/>'
        f'</linearGradient></defs>'
        if gradient
        else ''
    )
    # The mark is drawn across the FULL 180 viewBox rather than inset: the vector was traced
    # from the app icon, so its own padding is already the app icon's padding. Insetting it
    # again would make the extension's mark smaller than the dock's at the same size.
    return f"""<!doctype html>
<html><head><meta charset="utf-8"><style>
  html, body {{ margin: 0; padding: 0; background: transparent; }}
  svg {{ display: block; }}
</style></head>
<body>
<svg xmlns="http://www.w3.org/2000/svg" width="{size}" height="{size}" viewBox="0 0 180 180">
  {defs}
  <rect width="180" height="180" rx="{180 * RADIUS_RATIO:.2f}" fill="{NAVY}"/>
  <path fill-rule="evenodd" fill="{paint}" d="{path_d}"/>
</svg>
</body></html>"""


def render(out_dir: Path) -> list[Path]:
    from playwright.sync_api import sync_playwright

    out_dir.mkdir(parents=True, exist_ok=True)
    path_d = mark_path()
    written: list[Path] = []
    with sync_playwright() as pw:
        browser = pw.chromium.launch()
        try:
            for size in SIZES:
                # A fresh page per size: the viewport IS the icon, so the screenshot needs no
                # clip and cannot pick up a stale layout from the previous size.
                p = browser.new_page(viewport={'width': size, 'height': size})
                p.set_content(page(size, path_d))
                target = out_dir / f'icon-{size}.png'
                p.screenshot(path=target, omit_background=True)
                p.close()
                written.append(target)
        finally:
            browser.close()
    return written


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument(
        '--check',
        action='store_true',
        help='verify the committed PNGs match the vector; do not write them',
    )
    args = ap.parse_args()

    if not args.check:
        for f in render(OUT_DIR):
            print(f'wrote {f.relative_to(ROOT)}')
        return 0

    with tempfile.TemporaryDirectory() as tmp:
        fresh = render(Path(tmp))
        drifted = []
        for f in fresh:
            committed = OUT_DIR / f.name
            if not committed.exists():
                drifted.append(f'{f.name}: missing from {OUT_DIR.relative_to(ROOT)}')
            elif not filecmp.cmp(f, committed, shallow=False):
                drifted.append(f'{f.name}: differs from the vector')
        if drifted:
            print('extension icons are stale:', file=sys.stderr)
            for d in drifted:
                print(f'  {d}', file=sys.stderr)
            print(
                '\nre-run: python infra/scripts/gen_extension_icons.py',
                file=sys.stderr,
            )
            return 1
    print(f'extension icons match {VECTOR.relative_to(ROOT)}')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
