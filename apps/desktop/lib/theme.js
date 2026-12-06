// Colour theme (desktop only) — the on-disk half.
//
// The design system treats a missing `data-palette` as "classic"; the app's default is
// Iris, which the page's own markup carries (apps/frontend/index.html). The stored choice
// is stamped over it for the local window, and by index.html's cloud-window script for the
// cloud one. The View menu is the entire surface area of the choice.
//
// The renderer is not involved either: preload stamps the attribute on <html>
// before the page's own scripts run, which is why switching cannot flash.
//
// Split out of main.js (docs/CONTRIBUTING.md §3b). The store path is derived from
// an `appDir` ARGUMENT rather than a module constant on purpose: main.js redirects
// userData to a '-dev' sibling in dev builds, and it does that AFTER its requires
// run — a module-scope `path.join(app.getPath('userData'), …)` here would freeze
// the pre-redirect path and quietly write dev themes into the real app's dir.
const path = require('path');
const fs = require('fs');

const THEMES = [
  { id: 'classic', label: 'Classic (green)' },
  { id: 'iris', label: 'Iris (indigo)' },
];
const DEFAULT_THEME = 'iris';   // the founder's call (2026-10-15): Iris is the default look

function themeStore(appDir) {
  return path.join(appDir, 'theme.json');
}

function readTheme(appDir) {
  try {
    const raw = JSON.parse(fs.readFileSync(themeStore(appDir), 'utf8'));
    if (THEMES.some((t) => t.id === raw.palette)) return raw.palette;
  } catch {
    // No file yet, or it was hand-edited into nonsense. Either way: the default.
  }
  return DEFAULT_THEME;
}

// Returns { ok } | { ok:false, error } — the CALLER decides what a failed persist
// costs. In main.js it costs a log line and nothing else: a theme that fails to
// persist still applies for this session, and never fails the click.
function writeTheme(appDir, palette) {
  try {
    fs.writeFileSync(themeStore(appDir), JSON.stringify({ palette }, null, 2));
    return { ok: true };
  } catch (e) {
    return { ok: false, error: e.message };
  }
}

module.exports = { THEMES, DEFAULT_THEME, themeStore, readTheme, writeTheme };
