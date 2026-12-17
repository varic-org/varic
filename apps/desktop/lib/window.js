// The app window: how it is built, and what a close means.
//
// Electron-free like the rest of lib/ — the `BrowserWindow` constructor arrives on
// ctx, exactly as `safeStorage` does for install-secret.js, so this stays testable under a
// plain `node --test`.
//
// THE TRAP THIS FILE IS SHAPED AROUND is the preload path. In main.js it read
// `path.join(__dirname, 'preload.js')`, where `__dirname` IS apps/desktop. Moving that
// expression one directory down resolves it to apps/desktop/lib/preload.js — a file
// that does not exist — and ELECTRON DOES NOT COMPLAIN: the window opens, the UI
// renders, and every `window.varic.*` call in the renderer is silently undefined. No
// build error, no failing test, no log line. So the path comes from `ctx.appRoot`
// (main.js's own `__dirname` — the house rule for precisely this, see the ctx comment
// there and lib/menus.js), and window.test.js asserts the resolved file EXISTS rather
// than that the expression looks right.
const path = require('path');

const mainlock = require('./mainlock');
const webui = require('./webui');
const updates = require('./updates');
const { colours } = require('./backend/page');
const { isDark, palette } = require('./cloudview-paint');

// Split out of main.js at the window-lifecycle seam: the file sat at exactly 500 lines
// against a hard 500-line ceiling it is not grandfathered under, so the next feature
// needing an IPC channel would have hit a red gate before it could add one.

/** The BrowserWindow options. Exported so the preload path is assertable on its own. */
function windowOptions(ctx) {
  return {
    width: 1200,
    height: 800,
    // No separate title bar. It was a black strip above a light app — the native
    // bar follows the SYSTEM appearance, which has nothing to do with the palette
    // or colour mode the app is running, so on a dark-mode Mac it never matched.
    // hiddenInset keeps the traffic lights (inset, native positioning) and hands
    // the whole window to the app; macOS-only, ignored elsewhere.
    ...(process.platform === 'darwin' ? { titleBarStyle: 'hiddenInset' } : {}),
    // Linux has no app bundle to take the window's icon from: an AppImage's window is the
    // generic one in the dock and the switcher unless it is named here.
    ...(process.platform === 'linux' ? { icon: path.join(ctx.appRoot, 'assets', 'icon.png') } : {}),
    // What the window is before its first page has drawn: the colour of that page, not white.
    backgroundColor: colours(isDark(ctx), palette(ctx)).bg,
    webPreferences: {
      preload: path.join(ctx.appRoot, 'preload.js'),
      contextIsolation: true,
    },
  };
}

/**
 * Build the app window and return it. The caller assigns it: main.js owns the `win`
 * WRITE and hands it back out through a ctx getter, because a late-bound view fixes
 * READS, not WRITES (docs/CONTRIBUTING.md §3b).
 *
 * `isQuitting` is a FUNCTION for the same reason — the flag lives in main.js and flips
 * long after this call. Passing the boolean would freeze `false` here and make every
 * real quit hang on a window that refuses to close.
 */
function createWindow(ctx, { isQuitting, onReady }) {
  const win = new ctx.BrowserWindow(windowOptions(ctx));
  // Dev: auto-open DevTools (detached) so renderer errors are visible. Off when packaged.
  if (!ctx.packaged) win.webContents.openDevTools({ mode: 'detach' });
  // Before any page is loaded: the window may only ever be at the app's own page.
  mainlock.install(ctx, win.webContents);
  webui.applyTitleBarChrome(win.webContents);
  // Close-to-tray: closing the window hides it and keeps the supervisor alive.
  // Only a real quit lets the window actually close.
  win.on('close', (e) => {
    if (isQuitting()) return;
    e.preventDefault();
    win.hide();
  });
  // Back at the window: a server deployed meanwhile is seen now (throttled there).
  win.on('focus', () => updates.shellUpdateOnFocus(ctx));
  // No first-launch screen: always start services and open straight to the web Projects page.
  onReady();
  return win;
}

module.exports = { createWindow, windowOptions };
