# varic brand assets

Single source of truth for the **varic** logo across all apps. Drop the master
vector/raster files here; per-app copies (favicons, the desktop app icon) are
derived from these.

The four logos shared in design (for reference):

| # | Description                                  | Master filename            |
|---|----------------------------------------------|----------------------------|
| 1 | Horizontal lockup: mark + "varic" wordmark, black on white | `varic-logo-full.svg` |
| 2 | Mark only (the "vk" monogram), black         | `varic-mark.svg`           |
| 3 | Mark only, blue 3D glow on grey (dark)        | `varic-mark-dark.png`      |
| 4 | Full lockup, blue glow on grey (dark)         | `varic-logo-full-dark.png` |

Keep the **original** files exactly as exported in `source/` (archival, untouched).
Prefer **SVG** for #1 and #2 — they scale crisply in UI and favicons. PNGs are
fine for the glow/dark treatments (#3, #4) which can't be vectorised cleanly.

## Where each asset is used (drop targets)

### Shared (here)
- `varic-logo-full.svg`, `varic-mark.svg` — imported by the in-app `<Logo>` /
  `<Wordmark>` component in `@varic/ui` (to be built). Both web apps render the
  header logo from here — **do not copy into each app**.

### Frontend web app — `apps/frontend/public/`
- `favicon.svg`        — modern browsers (from the **mark**, #2)
- `favicon.ico`        — legacy fallback, 32×32 (derived from the mark)
- `apple-touch-icon.png` — 180×180 (mark on a solid tile)
- `og-image.png`       — 1200×630 social card (optional, full lockup)
- index.html `<head>` gets the `<link rel="icon">` tags at implementation time.

### Control panel — `apps/control-panel/public/`
- Same favicon set as frontend (`favicon.svg`, `favicon.ico`, `apple-touch-icon.png`).
  (`public/` already exists here with `robots.txt`.)

### Desktop app — `apps/desktop/build/`  (electron-builder buildResources)
- `icon.icns` — macOS app/dock/dmg icon (from 1024×1024 master)
- `icon.ico`  — Windows installer/app icon (multi-size)
- `icon.png`  — Linux AppImage, 512×512
electron-builder auto-picks these by filename — no config change needed.

### Desktop in-app + tray — `apps/desktop/assets/`
- `varic-mark.png` — logo on the onboarding screen (`renderer/index.html`)
- `trayTemplate.png` / `trayTemplate@2x.png` — macOS menu-bar tray. These are
  **monochrome templates** (black mark on transparent, 16×16 + 32×32). The black
  mark (#2) is the right source. Existing files are placeholders — replace.

## Generating the derived sizes

Once the master SVG/PNG is in `source/`, the favicon set + .icns/.ico can be
generated (ImageMagick / `png2icns` / `iconutil`). Ask and I'll script it.
