// THE WORKSPACE MENU OVER A CLOUD PAGE. The hosted page is a remote site and is never told this
// computer's workspace names, so it draws the menu's button alone. Pressed, the button goes to a
// door of the shell's (lib/cloudroutes.js `menuDoor`), and the menu is this computer's own page
// (MENU_PAGE, the same component as on the Local side), see-through, in a view over the hosted one.
//
// That page has the app's own bridge and is held to the app's own origin (lib/mainlock.js). The
// hosted page cannot reach it, read it, or tell what was chosen.
//
// Electron-free like the rest of lib/.
const path = require('path');

const mainlock = require('./mainlock');
const paint = require('./cloudview-paint');
const { appOrigin, isPageOf } = require('./sender');
const { cloudPath, PERSONAL_PATH } = require('./cloudroutes');

const MENU_PAGE = '/workspace-menu';
const DONE = 'workspace-menu-done';
const OPEN = 'workspace-menu';

/**
 * Register 'workspace-menu-done' and return `{ open, close, warm, contents }`.
 * `open(at)`: the menu under the button at `at` ({ x, y, w, h }); false while this computer's
 * server is not up. `warm()` loads its page ahead of the first press.
 * `home()` is lib/cloudview.js's door home; `dismiss()` its hosted page taken away.
 */
function install(ctx, ipcMain, { home, dismiss, focus }) {
  let view = null;
  let on = null; // the window it was built for
  let ready = null; // its page, loaded and rendered
  let from = null; // the origin that page came from: the port changes on a restart
  let up = false;

  const live = () => (ctx.win && !ctx.win.isDestroyed() ? ctx.win : null);
  const fit = () => {
    if (!view || !on || on.isDestroyed()) return;
    const [width, height] = on.getContentSize();
    view.setBounds({ x: 0, y: 0, width, height });
  };

  function build(win) {
    const v = new ctx.WebContentsView({ webPreferences: { preload: path.join(ctx.appRoot, 'preload.js'), contextIsolation: true } });
    view = v;
    on = win;
    from = null;
    v.setBackgroundColor(paint.TRANSPARENT);
    v.setVisible(false);
    mainlock.install(ctx, v.webContents);
    win.contentView.addChildView(v);
    win.on('resize', fit);
    win.once('closed', () => {
      try { v.webContents.close(); } catch { /* already gone */ }
      if (view === v) { view = null; on = null; ready = null; from = null; up = false; }
    });
  }

  function load() {
    const win = live();
    const origin = appOrigin(ctx);
    if (!win || !origin) return null;
    if (!view || on !== win) build(win);
    const wc = view.webContents;
    // Loaded, and still there: a page that lost its session has gone to the sign-in.
    if (from === origin && wc.getURL().startsWith(`${origin}${MENU_PAGE}`)) return ready;
    from = origin;
    fit();
    const loaded = wc.loadURL(`${origin}${MENU_PAGE}`);
    Promise.resolve(loaded).catch(() => { from = null; });
    ready = paint.rendered(wc, loaded);
    return ready;
  }

  function open(at) {
    const page = load();
    if (!page) return false;
    up = true;
    page.then(() => {
      const win = live();
      if (!up || !view || on !== win) return;
      const wc = view.webContents;
      wc.send('palette', paint.palette(ctx));
      wc.send('cloud-changed'); // both lists are read again
      wc.send(OPEN, at);
      win.contentView.addChildView(view); // again: above the hosted page
      fit();
      view.setVisible(true);
      wc.focus();
    });
    return true;
  }

  function close() {
    if (!up) return;
    up = false;
    if (view) view.setVisible(false);
    focus();
  }

  // What was chosen is on this computer: its page at `to` in front, once that page has drawn.
  async function go(to) {
    if (to === PERSONAL_PATH) return void home();
    const dest = cloudPath(to);
    const origin = appOrigin(ctx);
    const win = live();
    if (!dest || !origin || !win) return;
    await paint.rendered(win.webContents, win.webContents.loadURL(`${origin}${dest}`));
    dismiss();
  }

  ipcMain.handle(DONE, async (event, args) => {
    if (!view || !isPageOf(ctx, event, view.webContents)) return;
    close();
    if (args && args.path) await go(args.path);
  });

  return { open, close, warm: () => { load(); }, contents: () => (view ? view.webContents : null) };
}

module.exports = { install, MENU_PAGE, DONE, OPEN };
