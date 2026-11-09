// The host context handed to every lib/ipc-*.js sibling — built here, OWNED by
// main.js (docs/CONTRIBUTING.md §3b).
//
// `win`, `supervisor`, `runtime`, `hostToken` and `lastSnapshot` are GETTERS on
// purpose, fed by reader functions rather than values. main.js owns those WRITES
// (createWindow, startServices, stop/restart), and a context that had copied the
// value would freeze the boot-time null forever — every sibling's fetch would then
// short-circuit on "Services not running" while the app was plainly running.
// docs/CONTRIBUTING.md §3b: "a late-bound view fixes READS, not WRITES."
//
// The Electron surface (`safeStorage`, `dialog`, `shell`, `Notification`, the
// `BrowserWindow`/`Menu`/`Tray`/`nativeImage` constructors, and `app.isPackaged`
// as a plain boolean) is INJECTED by the caller rather than required in the
// siblings: every module under lib/ is Electron-free so it stays unit-testable
// under a plain `node --test`, exactly as `install-secret.js` already takes `safeStorage`
// as an argument and `Supervisor` takes `spawnFn`. Nothing under lib/ says
// `require('electron')` — only main.js and preload.js do, which is what keeps that
// property checkable by grep. This module included: it is handed the surface.
const menus = require('./menus');

// `deps` is every plain value the context carries (appRoot, appDir, the injected
// Electron surface, log/send/showWindow/quitApp …) plus the five `get*` readers,
// which are turned into getters and do NOT survive onto the context itself.
function makeHostContext(deps) {
  const { getWin, getSupervisor, getRuntime, getHostToken, getLastSnapshot, ...values } = deps;
  const ctx = {
    ...values,
    get win() { return getWin(); },
    get supervisor() { return getSupervisor(); },
    get runtime() { return getRuntime(); },
    get hostToken() { return getHostToken(); },
    get lastSnapshot() { return getLastSnapshot(); },
  };
  // Attached AFTER the object exists, not inside the literal: both are one-line hops
  // back into menus.js with this very context, and inside the literal there is nothing
  // to close over yet. Getting this wrong is silent — the tray just stops updating.
  ctx.refreshTray = () => menus.refreshTray(ctx);
  ctx.openDownloadPage = () => menus.openDownloadPage(ctx);
  return ctx;
}

module.exports = { makeHostContext };
