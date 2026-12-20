// The team server's workspaces, for the local page's switcher (preload.js `teamWorkspaces`),
// asked with the team page's sign-in (lib/cloudgate.js). This computer's own the page reads from
// its own backend. Opening a team one makes it active on that server and shows its page
// (lib/cloudview.js). The team page is never given this computer's list (cloud-preload.js).
//
// Electron-free like the rest of lib/.
const cloudgate = require('./cloudgate');
const front = require('./front');
const { HOME_PATH } = require('./cloudroutes');
const { fromAppPage } = require('./sender');

const CHANNELS = { list: 'team-workspaces', openTeam: 'open-team-workspace' };

/** Register 'team-workspaces' and 'open-team-workspace'. `cloud` is lib/cloudview.js's install.
 *  Also `land(id)`, the server's side in front (on workspace `id` when the account is in it), and
 *  `reopen()`, the same at launch when it was in front last. */
function install(ctx, ipcMain, { cloud }) {
  // `state`: 'none' (no server), 'in', 'out' or 'unreachable'. `ever`: signed in here before. `invited`: an invitation's link opened the app.
  // `locked`: IT fixed the server, a broken managed address (state 'none') included.
  async function team() {
    const { locked } = ctx.server;
    if (!cloud.origin) return { origin: null, host: '', locked, state: 'none', ever: false, email: '', workspaces: [] };
    const got = await cloud.server.account();
    if (got.state === 'in') cloudgate.remember(ctx.appDir);
    return { origin: cloud.origin, host: new URL(cloud.origin).host, locked, ever: cloudgate.everSignedIn(ctx.appDir), invited: cloudgate.wasInvited(ctx.appDir), ...got };
  }

  // Signed in, the workspace is made active first; signed out, the team page's own sign-in comes up.
  async function openTeam(id) {
    if (!Number.isSafeInteger(id) || id < 1) return { ok: false, error: 'That is not a workspace.' };
    if (!cloud.origin) return cloud.open(HOME_PATH);
    if ((await cloud.server.me()).state === 'in') {
      let res = null;
      try { res = await cloud.server.send('POST', `/api/devtools/workspaces/${id}/activate/`, {}); } catch { /* answered below */ }
      if (!res) return { ok: false, error: cloudgate.UNREACHABLE };
      if (!res.ok) return { ok: false, error: 'Your Varic server would not open that workspace.' };
      cloud.stale();
    }
    const { res, done } = cloud.show(HOME_PATH);
    await done;
    return res;
  }

  async function land(id) {
    const opened = front.idOf(id) ? await openTeam(id) : null;
    if (opened && opened.ok) {
      cloudgate.rememberInvited(ctx.appDir); // theirs, or they are signing in to it
      return opened;
    }
    const { res, done } = cloud.show(HOME_PATH);
    await done;
    return res;
  }
  function reopen() {
    const last = front.read(ctx.appDir);
    return last.cloud && cloud.origin ? land(last.workspace) : null;
  }

  const fromMain = fromAppPage(ctx);
  ipcMain.handle(CHANNELS.list, (event) => (fromMain(event) ? team() : null));
  ipcMain.handle(CHANNELS.openTeam, (event, args) => (fromMain(event) ? openTeam(args && args.id) : { ok: false, error: 'Not allowed.' }));
  return { team, openTeam, land, reopen };
}

module.exports = { install, CHANNELS };
