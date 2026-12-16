// Body of the `install-hosted` IPC handler: download the server Varic runs for a connection
// (lib/hosted.js), on the page's first save of one. The registration, and its app-window
// gate, stay in main.js (docs/CONTRIBUTING.md §3b).
//
// An unpackaged dev build has no feed carrying the tarball, so VARIC_HOSTED_MONGODB_TARBALL_URL
// names one there (a local `infra/scripts/pack_hosted_mongodb.py` output, served over http).
// A packaged app ignores it. The pinned sha256 is checked either way.
const hosted = require('./hosted');
const { paths } = require('./backend/launch');

const TARBALL_ENV = 'VARIC_HOSTED_MONGODB_TARBALL_URL';

/** { ok, dir?, reason }. Never throws across the IPC boundary. */
async function installHosted(ctx, { id } = {}, env = process.env, install = hosted.installMongodb) {
  if (id !== 'mongodb') return { ok: false, reason: 'Varic does not run that server here.' };
  const tarballUrl = (!ctx.packaged && env[TARBALL_ENV]) || undefined;
  return install({ dataDir: paths(ctx).dataDir, releasesBase: ctx.server && ctx.server.releasesBase, tarballUrl });
}

module.exports = { installHosted, TARBALL_ENV };
