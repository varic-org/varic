// Tray + application menu: everything the user can click OUTSIDE the web UI.
//
// Electron-free like the rest of lib/ — `Menu`, `Tray` and `nativeImage` arrive
// through the host context exactly as `safeStorage`/`dialog`/`shell` already do,
// so this module loads under a plain `node --test`.
//
// This module OWNS `tray`. main.js owns `win`/`supervisor`/`runtime` and reads
// them back through ctx getters, but the tray handle is written by createTray and
// read by refreshTray and nothing else — and docs/CONTRIBUTING.md §3b is explicit
// that state travels with the code that mutates it. Same reason updates.js owns
// availableShellUpdate. `lastSnapshot` is the mirror image: main.js writes it from
// four places, so it stays there and arrives here as a ctx getter.
const path = require('path');
const fs = require('fs');

const { statusLine, trayTitle } = require('./traystatus');
const theme = require('./theme');
const updates = require('./updates');

let tray = null;

// Tray icon. Packaged: shipped via extraResources -> resourcesPath/assets.
// Dev: desktop/assets. macOS takes the black glyph whose name ends in Template.png, so
// Electron themes it light/dark. Nothing else themes a template: on a Linux panel or the
// Windows taskbar that glyph is black on dark, so they take the app's own mark.
// ctx.appRoot is main.js's __dirname — passed rather than derived, because this
// file sits one level deeper and a hand-counted '..' is a silent wrong icon.
function trayIconPath(ctx, platform = process.platform) {
  const name = platform === 'darwin' ? 'trayTemplate.png' : 'tray.png';
  const packaged = path.join(process.resourcesPath || '', 'assets', name);
  if (fs.existsSync(packaged)) return packaged;
  return path.join(ctx.appRoot, 'assets', name);
}

// --- tray (menu-bar) -------------------------------------------------------
// Lives in the menu bar; the app keeps supervising in the background even when
// the window is closed. Rebuilt on every supervisor `status` event.
function buildTrayMenu(ctx) {
  const items = [
    { label: statusLine(ctx.lastSnapshot), enabled: false },
    { type: 'separator' },
  ];
  // Only appears once a newer signed version is detected. Clicking installs it once it is
  // downloaded (lib/shell-install.js), else opens the download page.
  const shellUpdate = updates.shellUpdateAvailable();
  if (shellUpdate) {
    items.push({ label: shellUpdate.ready ? `Update to v${shellUpdate.version}` : `Download update (v${shellUpdate.version})…`, click: () => ctx.installShellUpdate() });
    items.push({ type: 'separator' });
  }
  items.push({ label: 'Open varic', click: () => ctx.showWindow() });
  items.push({ label: 'Quit varic', click: () => ctx.quitApp() });
  return ctx.Menu.buildFromTemplate(items);
}

// Apply a colour theme: persist it (lib/theme.js), push it to every open window,
// and rebuild the app menu so the radio ticks move to the new choice.
function setTheme(ctx, palette) {
  const res = theme.writeTheme(ctx.dataDir, palette);
  // A theme that fails to persist still applies for this session — worth a log
  // line, never worth failing the click.
  if (!res.ok) ctx.log({ stream: 'stderr', line: `theme: could not persist choice (${res.error})` });
  for (const w of ctx.BrowserWindow.getAllWindows()) w.webContents.send('palette', palette);
  if (ctx.onTheme) ctx.onTheme(); // the shell's own update strip (lib/updatestrip.js)
  installAppMenu(ctx);
}

function onVisible(ctx, act) {
  const wc = ctx.visibleContents && ctx.visibleContents();
  if (wc) act(wc);
}

// Application menu (carries keyboard accelerators — distinct from the tray menu).
// Without an explicit app menu set, a packaged build has NO View → no way to open
// DevTools (⌥⌘I / Ctrl+Shift+I). Reload/Force Reload sit alongside it for recovery.
// The app's own menu, spelled out (the `appMenu` role cannot take an item): "Change server…"
// opens the chooser (lib/serverchoose.js) from anywhere, signed in or not.
function appSubmenu(ctx, platform = process.platform) {
  const change = { label: 'Change server…', click: () => ctx.chooseServer() };
  if (platform !== 'darwin') return { label: 'Varic', submenu: [change, { type: 'separator' }, { role: 'quit' }] };
  return {
    role: 'appMenu',
    submenu: [
      { role: 'about' }, { type: 'separator' }, change, { type: 'separator' }, { role: 'services' }, { type: 'separator' },
      { role: 'hide' }, { role: 'hideOthers' }, { role: 'unhide' }, { type: 'separator' }, { role: 'quit' },
    ],
  };
}

function buildAppMenu(ctx) {
  const template = [
    appSubmenu(ctx),
    { role: 'editMenu' },
    {
      label: 'View',
      submenu: [
        // Not the roles: those act on the window's own page, and the page in front may be
        // the cloud view laid over it (lib/cloudview.js).
        { label: 'Back', accelerator: 'CmdOrCtrl+[', click: () => onVisible(ctx, (wc) => { if (wc.navigationHistory.canGoBack()) wc.navigationHistory.goBack(); }) },
        { label: 'Reload', accelerator: 'CmdOrCtrl+R', click: () => onVisible(ctx, (wc) => wc.reload()) },
        { label: 'Force Reload', accelerator: 'Shift+CmdOrCtrl+R', click: () => onVisible(ctx, (wc) => wc.reloadIgnoringCache()) },
        { type: 'separator' },
        { label: 'Toggle Developer Tools', accelerator: process.platform === 'darwin' ? 'Alt+Command+I' : 'Ctrl+Shift+I', click: () => onVisible(ctx, (wc) => wc.toggleDevTools()) },
        { type: 'separator' },
        { role: 'resetZoom' },
        { role: 'zoomIn' },
        { role: 'zoomOut' },
        { type: 'separator' },
        { role: 'togglefullscreen' },
        { type: 'separator' },
        {
          label: 'Colour Theme',
          submenu: theme.THEMES.map((t) => ({
            label: t.label,
            type: 'radio',
            checked: theme.readTheme(ctx.dataDir) === t.id,
            click: () => setTheme(ctx, t.id),
          })),
        },
      ],
    },
    { role: 'windowMenu' },
  ];
  return ctx.Menu.buildFromTemplate(template);
}

// Build AND install in one call: every caller wanted both, and splitting them is
// how a menu gets rebuilt and then never set.
function installAppMenu(ctx) {
  ctx.Menu.setApplicationMenu(buildAppMenu(ctx));
}

// Open the download page in the user's browser: Update's fallback when the downloaded
// update cannot install here (lib/updates.js installShellUpdate).
function openDownloadPage(ctx) {
  ctx.shell.openExternal(ctx.downloadPageUrl);
}

function refreshTray(ctx) {
  if (!tray) return;
  tray.setContextMenu(buildTrayMenu(ctx));
  tray.setTitle(trayTitle(ctx.lastSnapshot)); // short ● when up, blank otherwise
}

function createTray(ctx) {
  if (tray) return;
  const img = ctx.nativeImage.createFromPath(trayIconPath(ctx));
  if (process.platform === 'darwin') img.setTemplateImage(true); // macOS auto-themes black-on-transparent glyph
  tray = new ctx.Tray(img);
  tray.setToolTip('varic');
  tray.on('click', () => ctx.showWindow()); // single-click opens on macOS too
  refreshTray(ctx);
}

module.exports = {
  buildTrayMenu,
  buildAppMenu,
  appSubmenu,
  installAppMenu,
  setTheme,
  openDownloadPage,
  refreshTray,
  createTray,
  trayIconPath,
};
