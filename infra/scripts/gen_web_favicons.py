#!/usr/bin/env python3
"""Render the web apps' favicons from the committed brand vector: favicon-16.png,
favicon-32.png, apple-touch-icon.png and favicon.ico in apps/frontend/public/ and
apps/control-panel/public/, and apps/docs/public/favicon.svg.

Same tile as the extension icons (gen_extension_icons.py page()): #5E5CE6, white mark. A
filled tile reads on a light tab bar and a dark one alike, where a bare indigo mark sinks
into the dark one. apple-touch-icon.png is the same picture square and full-bleed: iOS
applies its own corner mask, and a rounded tile under it shows the background at the corners.

Every byte is derived: the .ico is Chromium-rendered 16/32/48 frames packed by Pillow, which
encodes the same pixels to the same bytes, so --check can diff it like the PNGs.

Usage:  python infra/scripts/gen_web_favicons.py [--check]      (needs playwright + Pillow)

    --check  re-render into a temp dir and diff against what is committed; exit non-zero on
             any drift. Writes nothing.
"""

from __future__ import annotations

import argparse
import filecmp
import io
import sys
import tempfile
from pathlib import Path

from gen_extension_icons import MARK, RADIUS_RATIO, TILE, mark_path, page

ROOT = Path(__file__).resolve().parents[2]
WEB_DIRS = ('apps/frontend/public', 'apps/control-panel/public')
ICO_SIZES = (16, 32, 48)
DOCS_SVG = 'apps/docs/public/favicon.svg'


def touch_page(size: int, path_d: str) -> str:
    return page(size, path_d).replace(f' rx="{180 * RADIUS_RATIO:.2f}"', '')


def svg(path_d: str) -> str:
    return (
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 180 180">\n'
        f'  <rect width="180" height="180" rx="{180 * RADIUS_RATIO:.2f}" fill="{TILE}"/>\n'
        f'  <path fill-rule="evenodd" fill="{MARK}" d="{path_d}"/>\n'
        '</svg>\n'
    )


def targets() -> list[str]:
    return [
        f'{d}/{name}'
        for d in WEB_DIRS
        for name in ('favicon-16.png', 'favicon-32.png', 'apple-touch-icon.png', 'favicon.ico')
    ] + [DOCS_SVG]


def render(out_root: Path) -> None:
    from PIL import Image
    from playwright.sync_api import sync_playwright

    path_d = mark_path()
    frames: dict[int, bytes] = {}
    with sync_playwright() as pw:
        browser = pw.chromium.launch()
        try:
            for size, html in [(n, page(n, path_d)) for n in ICO_SIZES] + [
                (180, touch_page(180, path_d))
            ]:
                p = browser.new_page(viewport={'width': size, 'height': size})
                p.set_content(html)
                frames[size] = p.screenshot(omit_background=True)
                p.close()
        finally:
            browser.close()

    images = [Image.open(io.BytesIO(frames[n])).convert('RGBA') for n in ICO_SIZES]
    for d in WEB_DIRS:
        out = out_root / d
        out.mkdir(parents=True, exist_ok=True)
        (out / 'favicon-16.png').write_bytes(frames[16])
        (out / 'favicon-32.png').write_bytes(frames[32])
        (out / 'apple-touch-icon.png').write_bytes(frames[180])
        images[-1].save(
            out / 'favicon.ico',
            format='ICO',
            sizes=[(n, n) for n in ICO_SIZES],
            append_images=images[:-1],
        )
    docs = out_root / DOCS_SVG
    docs.parent.mkdir(parents=True, exist_ok=True)
    docs.write_text(svg(path_d), encoding='utf-8')


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument(
        '--check', action='store_true', help='verify the committed files; write nothing'
    )
    if not ap.parse_args().check:
        render(ROOT)
        for rel in targets():
            print(f'wrote {rel}')
        return 0
    with tempfile.TemporaryDirectory() as tmp:
        render(Path(tmp))
        stale = [
            rel
            for rel in targets()
            if not (ROOT / rel).exists()
            or not filecmp.cmp(Path(tmp) / rel, ROOT / rel, shallow=False)
        ]
    if stale:
        for rel in stale:
            print(f'{rel}: differs from the vector', file=sys.stderr)
        print('\nre-run: python infra/scripts/gen_web_favicons.py', file=sys.stderr)
        return 1
    print('web favicons match the vector')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
