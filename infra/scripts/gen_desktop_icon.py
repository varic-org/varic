#!/usr/bin/env python3
"""Render the desktop app icon -- apps/desktop/build/icon.png (1024) and
apps/desktop/assets/icon.png (256) -- and the Linux/Windows tray icon
(apps/desktop/assets/tray.png, 32) from the committed brand vector.

WHY A SCRIPT. Same reason as gen_extension_icons.py: the vector
(packages/ui/src/assets/brand/varic-mark.svg) is the only place the shape is defined, so the
icon is derived from it rather than kept as a hand-exported blob. build/icon.ico is in turn
written from build/icon.png by gen_desktop_ico.py -- run that after this.

WHITE TILE, #5E5CE6 MARK. The tile is white and the mark takes the brand's light-ground
indigo (packages/ui `brand.solid`): 4.9:1 on white, over the 3:1 WCAG 1.4.11 sets for a
meaningful graphic.

macOS GRID. The tile is 824px on the 1024 canvas with 100px all round, the size Apple's icon
template gives an app icon, so the dock draws it at the same size as its neighbours; the margin
carries a soft drop shadow, which is also what keeps a white tile from dissolving into a light
Finder window. Everything scales with the canvas, so the 256px copy is the same picture. The
tray icon is the same tile full-bleed and unshadowed: at 32px a margin is just a smaller icon.

Rendered through headless Chromium, as the extension icons are.

Usage:  python infra/scripts/gen_desktop_icon.py [--check]      (needs playwright)

    --check  re-render into a temp dir and diff against what is committed; exit non-zero on
             any drift. Writes nothing.
"""

from __future__ import annotations

import argparse
import filecmp
import sys
import tempfile
from pathlib import Path

from gen_extension_icons import RADIUS_RATIO, mark_path

ROOT = Path(__file__).resolve().parents[2]
TILE = '#FFFFFF'
MARK = '#5E5CE6'
# Apple's grid on a 1024 canvas: 824 tile, 100 margin. In 1024ths so every size agrees.
INSET = 100 / 1024
MARK_SCALE = 0.78
# (path, size, on the macOS grid?)
TARGETS = (
    ('apps/desktop/build/icon.png', 1024, True),
    ('apps/desktop/assets/icon.png', 256, True),
    ('apps/desktop/assets/tray.png', 32, False),
)


def page(size: int, path_d: str, grid: bool) -> str:
    inset = size * INSET if grid else 0
    shadow = (
        f'filter: drop-shadow(0 {size * 0.01:.2f}px {size * 0.012:.2f}px rgba(0, 0, 0, 0.28));'
        if grid
        else ''
    )
    tile = size - 2 * inset
    # The vector was traced from the small web tile, whose mark runs nearly edge to edge; the
    # app icon's mark spans two thirds of the tile, so it is drawn at MARK_SCALE about the
    # centre.
    m = (1 - MARK_SCALE) * 90
    return f"""<!doctype html>
<html><head><meta charset="utf-8"><style>
  html, body {{ margin: 0; padding: 0; background: transparent; }}
  svg {{ display: block; position: absolute; left: {inset}px; top: {inset}px; {shadow} }}
</style></head>
<body>
<svg xmlns="http://www.w3.org/2000/svg" width="{tile}" height="{tile}" viewBox="0 0 180 180">
  <rect width="180" height="180" rx="{180 * RADIUS_RATIO:.2f}" fill="{TILE}"/>
  <path transform="translate({m:.2f} {m:.2f}) scale({MARK_SCALE})" fill-rule="evenodd" fill="{MARK}" d="{path_d}"/>
</svg>
</body></html>"""


def render(out_root: Path) -> list[Path]:
    from playwright.sync_api import sync_playwright

    path_d = mark_path()
    written: list[Path] = []
    with sync_playwright() as pw:
        browser = pw.chromium.launch()
        try:
            for rel, size, grid in TARGETS:
                target = out_root / rel
                target.parent.mkdir(parents=True, exist_ok=True)
                p = browser.new_page(viewport={'width': size, 'height': size})
                p.set_content(page(size, path_d, grid))
                p.screenshot(path=target, omit_background=True)
                p.close()
                written.append(target)
        finally:
            browser.close()
    return written


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument('--check', action='store_true', help='verify the committed PNGs; write nothing')
    if not ap.parse_args().check:
        for f in render(ROOT):
            print(f'wrote {f.relative_to(ROOT)}')
        return 0
    with tempfile.TemporaryDirectory() as tmp:
        stale = [
            rel
            for (rel, _, _), fresh in zip(TARGETS, render(Path(tmp)), strict=True)
            if not (ROOT / rel).exists() or not filecmp.cmp(fresh, ROOT / rel, shallow=False)
        ]
    if stale:
        for rel in stale:
            print(f'{rel}: differs from the vector', file=sys.stderr)
        print('\nre-run: python infra/scripts/gen_desktop_icon.py', file=sys.stderr)
        return 1
    print('desktop icons match the vector')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
