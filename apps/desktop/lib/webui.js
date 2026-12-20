// What the shell does to a page it loaded (the local one, and the cloud view's): the window chrome it injects, and sending the
// loaded window somewhere for a deep link. (Loading the page is lib/backend/django.js `loadUi`.)
//
// Electron-free like the rest of lib/ — the window arrives as `ctx.win`, a GETTER on the host
// context: main.js owns that write.

// The shell owns the consequences of hiding its own title bar. This was tried
// first as an attribute stamped from preload plus rules in the app's CSS, and it
// silently did nothing: preload runs before the parser creates <html>, so
// `document.documentElement` is null and the stamp was skipped — no padding, no
// drag, no error. insertCSS after the page loads has no such timing to get
// wrong, and it puts the rules where the decision was made instead of asking
// apps/frontend to carry chrome it does not own.
const TITLE_BAR_CSS = `
        /* The header IS the title bar now: it drags, and it starts clear of the
           traffic lights. It is the one <nav> with no aria-label: the rails and section
           lists name themselves, and padding them pushed their items off. Every control
           opts out — a drag region swallows clicks
           on whatever it covers, so the header would otherwise eat its own
           toolbar. */
        nav:not([aria-label]) { padding-left: 82px !important; -webkit-app-region: drag; }
        nav:not([aria-label]) button, nav:not([aria-label]) a, nav:not([aria-label]) input,
        nav:not([aria-label]) [role="button"], nav:not([aria-label]) [role="menu"] {
          -webkit-app-region: no-drag;
        }
        /* Login, Signup, Onboarding, Verify and Invite render no header at all —
           the screens someone hits first would be a window that cannot move. */
        #root:not(:has(nav)) { -webkit-app-region: drag; }
        #root:not(:has(nav)) button, #root:not(:has(nav)) a,
        #root:not(:has(nav)) input, #root:not(:has(nav)) textarea,
        #root:not(:has(nav)) select, #root:not(:has(nav)) [role="button"] {
          -webkit-app-region: no-drag;
        }
        /* A drag region belongs to the WINDOW: the root above would swallow real clicks on the
           shell's own views over the sign-in, unreachable from here (lib/serverchoose.js): the
           "Change server" strip on the bottom edge (STRIP) and Back, top left (BACK). Two holes
           their size, plus a margin. */
        #root:not(:has(nav))::after {
          content: ''; position: fixed; left: 50%; bottom: 0; width: 400px; height: 48px;
          transform: translateX(-50%); pointer-events: none; -webkit-app-region: no-drag;
        }
        #root:not(:has(nav))::before {
          content: ''; position: fixed; left: 12px; top: 40px; width: 96px; height: 44px;
          pointer-events: none; -webkit-app-region: no-drag;
        }
      `;

function applyTitleBarChrome(webContents) {
  if (process.platform === 'darwin') {
    webContents.on('did-finish-load', () => {
      webContents.insertCSS(TITLE_BAR_CSS).catch(() => {
        // Cosmetic; a failed insert must never take the window down with it.
      });
    });
  }
}

// Send the already-loaded window to an in-app destination ('/devtools?…'), for a
// `varic://` deep link. Returns false when there is nothing loaded yet, which is the
// caller's signal to park the link until boot finishes.
//
// THE ORIGIN COMES FROM THE WINDOW, not from ctx.runtime: what actually loaded is the one
// base a link may be joined to, and a `data:` page (lib/backend/page.js — starting, or a
// failure sentence) is "nothing loaded yet".
// A BARE `varic://open` IS NOT A DESTINATION. It parses to '/' (deeplink.js) and means "bring
// the app up" — which the caller has already done as its own separate act: showWindow() shows
// and focuses the window before route() ever gets here. Loading on top of that is pure loss.
// loadURL tears the renderer down, and the surface it would destroy is the one that STARTED the
// round trip: the GitHub consent that returns with no project (the create wizard, every LOCAL
// project's Integrations row, and a CLOUD project's — its consent is in the system browser too,
// and its page is the cloud view over this one) comes home to '/', so the reload took the open
// wizard, every field typed into it and the poll waiting for the grant — then landed on home,
// which is nowhere the user was. Answer true, not false: false means "no page yet, park this link", and parking would
// only replay the same reload after the next load. Every NAMED destination still loads for real.
function navigateInApp(ctx, dest) {
  if (!ctx.win || ctx.win.isDestroyed()) return false;
  const current = (ctx.win.webContents && ctx.win.webContents.getURL()) || '';
  if (!/^https?:/.test(current)) return false;
  if (dest === '/') return true;
  ctx.win.loadURL(`${new URL(current).origin}${dest}`);
  return true;
}

module.exports = { applyTitleBarChrome, navigateInApp, TITLE_BAR_CSS };
