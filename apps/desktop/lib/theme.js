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
// The store is this computer's own folder (lib/devdata.js `personalDir`), passed in as `dir`:
// a choice of look is the person's, kept whichever server is chosen.
const path = require('path');
const fs = require('fs');

const THEMES = [
  { id: 'classic', label: 'Classic (green)' },
  { id: 'iris', label: 'Iris (indigo)' },
];
const DEFAULT_THEME = 'iris';   // the founder's call (2026-10-15): Iris is the default look

function themeStore(dir) {
  return path.join(dir, 'theme.json');
}

function readTheme(dir) {
  try {
    const raw = JSON.parse(fs.readFileSync(themeStore(dir), 'utf8'));
    if (THEMES.some((t) => t.id === raw.palette)) return raw.palette;
  } catch {
    // No file yet, or it was hand-edited into nonsense. Either way: the default.
  }
  return DEFAULT_THEME;
}

// Returns { ok } | { ok:false, error } — the CALLER decides what a failed persist
// costs. In main.js it costs a log line and nothing else: a theme that fails to
// persist still applies for this session, and never fails the click.
function writeTheme(dir, palette) {
  try {
    fs.mkdirSync(dir, { recursive: true });
    fs.writeFileSync(themeStore(dir), JSON.stringify({ palette }, null, 2));
    return { ok: true };
  } catch (e) {
    return { ok: false, error: e.message };
  }
}

module.exports = { THEMES, DEFAULT_THEME, themeStore, readTheme, writeTheme };
