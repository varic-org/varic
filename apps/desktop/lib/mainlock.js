// THE MAIN WINDOW STAYS ON THE APP'S OWN PAGE. preload.js puts `window.varic` on whatever
// document loads in that window, and the window had no lock: one click on a link in a chat
// answer (model output, which repository and ticket text can steer) took the whole window to
// that site, bridge included. lib/cloudview.js has held the cloud view to the hosted origin
// since it was built; this is the same hold for the window underneath it.
//
//   - a page may go to the app's own origin (lib/sender.js: the local server) and nowhere
//     else. Any other address is stopped; an https one opens in the user's browser through
//     lib/externalurl.js, the rest is dropped;
//   - a redirect is held to the same rule, so an allowed address cannot bounce elsewhere;
//   - a frame inside the page may hold the app's own content (and the blank and blob
//     documents the page itself makes), nothing from another site — and nothing is launched
//     for one: a frame is not a link somebody followed;
//   - no page opens a window. A `target="_blank"` link or a `window.open` to an https address
//     opens in the browser; a child window would have been built with this window's preload.
//
// THE SHELL'S OWN PAGES ARE NOT IN THE WAY. Electron emits `will-navigate` only for a
// navigation the PAGE starts, never for a `loadURL` — and every page the shell puts in this
// window is a `loadURL`: the starting page and the failure sentences (`data:`,
// lib/backend/page.js), the app itself (lib/backend/django.js `loadUi`), a deep link
// (lib/webui.js), the gate's blank page and the way back from the cloud view
// (lib/cloudview.js). `will-redirect` does fire for those, and the local server redirects
// only within itself.
//
// Electron-free like the rest of lib/: the webContents and `shell` arrive as arguments.
const { isAppPage } = require('./sender');
const { openExternalUrl } = require('./externalurl');

const BLANK = ['about:blank', 'about:srcdoc'];

/** May a frame inside the page hold `raw`? The app's own origin, a `blob:` that origin made,
 *  or an empty document. */
function mayFrame(ctx, raw) {
  const url = String(raw);
  if (BLANK.includes(url)) return true;
  return isAppPage(ctx, url.startsWith('blob:') ? url.slice(5) : url);
}

/** Hold `wc`, the main window's webContents. */
function install(ctx, wc) {
  // https or nothing: openExternalUrl refuses every other scheme by itself.
  const leave = (url) => { openExternalUrl(url, ctx.shell.openExternal).catch(() => {}); };
  const hold = (event, url) => {
    if (isAppPage(ctx, url)) return;
    event.preventDefault();
    leave(url);
  };
  const holdFrame = (event, url) => { if (!mayFrame(ctx, url)) event.preventDefault(); };

  wc.on('will-navigate', hold);
  wc.on('will-redirect', (event, url, _inPlace, isMainFrame) => (isMainFrame === false ? holdFrame(event, url) : hold(event, url)));
  // Every frame's navigations; the main frame's are will-navigate's, above.
  wc.on('will-frame-navigate', (event) => { if (!event.isMainFrame) holdFrame(event, event.url); });
  wc.setWindowOpenHandler(({ url }) => {
    leave(url);
    return { action: 'deny' };
  });
}

module.exports = { install, mayFrame };
