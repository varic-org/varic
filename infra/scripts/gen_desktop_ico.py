#!/usr/bin/env python3
"""Write apps/desktop/build/icon.ico -- the Windows installer's and app's icon -- from
apps/desktop/build/icon.png.

WHY A SCRIPT. The .ico is the 1024px app icon at the sizes Windows draws it (16 in a title
bar up to 256 in Explorer), in one file. `sips` and `iconutil` cannot write one, and a
hand-exported blob would be a second copy of the icon with nothing to say it is stale.
electron-builder refuses a Windows icon smaller than 256px, so 256 is always among them.
Every size is stored as a plain bitmap, not PNG-compressed: larger on disk, and read by
every tool that touches it on the way into the installer (rcedit, makensis).

Usage:  python infra/scripts/gen_desktop_ico.py [--check]      (needs Pillow)

    --check  exit non-zero if the committed .ico does not hold every size
"""

from __future__ import annotations

import sys
from pathlib import Path

from PIL import Image

ROOT = Path(__file__).resolve().parents[2]
SOURCE = ROOT / 'apps/desktop/build/icon.png'
OUT = ROOT / 'apps/desktop/build/icon.ico'
SIZES = [16, 24, 32, 48, 64, 128, 256]


def main() -> int:
    if '--check' in sys.argv[1:]:
        have = sorted(Image.open(OUT).info['sizes'])
        want = [(n, n) for n in SIZES]
        if have != want:
            print(f'{OUT}: holds {have}, wanted {want}', file=sys.stderr)
            return 1
        return 0
    Image.open(SOURCE).convert('RGBA').save(
        OUT, format='ICO', sizes=[(n, n) for n in SIZES], bitmap_format='bmp'
    )
    print(f'wrote {OUT} ({OUT.stat().st_size} bytes, sizes {SIZES})')
    return 0


if __name__ == '__main__':
    sys.exit(main())
