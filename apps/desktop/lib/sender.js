// WHO IS ASKING, and where the main window may be. Two questions with one answer — "the app's
// own page" — so they are answered in one place: an IPC channel that acts on the team
// server (lib/cloudview.js, lib/workspaces.js) and the main window's navigation lock
// (lib/mainlock.js) both read it from here.
//
// THE APP'S OWN PAGE is a document served by the local server this shell started:
// `ctx.runtime.baseUrl`, `http://127.0.0.1:<port>`, in a packaged app and under dev.sh alike
// (there is no separate dev-server origin; the backend serves the UI in both). It is read on
// every ask, never copied: the port changes on a restart, and while there is no server there
// is no own page at all. The shell's own `data:` pages (lib/backend/page.js) are NOT it: they
// have no origin, and nothing they need is behind this check.
//
// Electron-free like the rest of lib/.

function parse(raw) {
  try {
    return new URL(String(raw));
  } catch {
    return null;
  }
}

/** The origin of the app's own page, or null while there is no local server. */
function appOrigin(ctx) {
  const url = parse(ctx.runtime && ctx.runtime.baseUrl);
  return url && /^https?:$/.test(url.protocol) ? url.origin : null;
}

/** Is `raw` a page of the app's own? The PARSED origin, and http(s) only: a `blob:` or
 *  `filesystem:` url reports the origin that made it and is not a page the server served. */
function isAppPage(ctx, raw) {
  const url = parse(raw);
  const own = appOrigin(ctx);
  return !!url && !!own && /^https?:$/.test(url.protocol) && url.origin === own;
}

/** Did `wc`'s main frame, at a page of the app's own, send this IPC event? */
function isPageOf(ctx, event, wc) {
  if (!wc || !event || event.sender !== wc) return false;
  const frame = event.senderFrame;
  return !!frame && frame === wc.mainFrame && isAppPage(ctx, frame.url);
}

/**
 * Did the app's own page send this IPC event? All three, or it is refused:
 *   1. the sender is the main window's webContents, or the workspace menu's
 *      (lib/workspacemenu.js) — not the cloud view, not a child window;
 *   2. the frame that sent it is that webContents' MAIN frame — not an iframe inside it;
 *   3. the document in that frame is the app's own page — not whatever the window was
 *      navigated to. The webContents is the same object whatever it is showing.
 */
function fromAppPage(ctx) {
  return (event) => {
    const win = ctx.win;
    if (!win || win.isDestroyed()) return false;
    return isPageOf(ctx, event, win.webContents) || isPageOf(ctx, event, ctx.menuContents && ctx.menuContents());
  };
}

module.exports = { appOrigin, isAppPage, isPageOf, fromAppPage };
