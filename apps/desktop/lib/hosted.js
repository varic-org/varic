// The MCP servers Varic runs itself for the local backend: today MongoDB's. Not bundled with the
// app: downloaded from the build's own release feed on the first MongoDB connection, checked
// against the pinned sha256 BEFORE anything is extracted, extracted beside its final place and
// renamed into it, so <dataDir>/hosted/mongodb-<version>/ is whole or absent. The backend runs it
// with this app's own Node (ELECTRON_RUN_AS_NODE); hostedEnv is what it is told.
//
// Electron-free; fetch, tar and fs are injected, as in lib/ota.js, whose checks this reuses.
const fs = require('fs');
const path = require('path');
const { sha256File, defaultExtractFn } = require('./ota');

// infra/scripts/cli_versions.env MONGODB_MCP_VERSION / MONGODB_MCP_SHA256, the file
// infra/scripts/pack_hosted_mongodb.py makes (test_cli_version_lockstep holds them equal).
const MONGODB = {
  version: '3.5.0',
  sha256: '7c9b0b04f7f6e9675e1c847bc1c1f1401f44ec28c5ad430e2fb5f8517dda8275',
};
const ENTRY = ['node_modules', 'mongodb-mcp-server', 'dist', 'index.js'];

const mongodbDir = (dataDir, pin = MONGODB) => path.join(dataDir, 'hosted', `mongodb-${pin.version}`);

/** The local backend's env for the servers it hosts (lib/backend/launch.js serverEnv). */
function hostedEnv(dataDir, execPath = process.execPath) {
  return { VARIC_HOSTED_NODE: execPath, VARIC_HOSTED_NODE_IS_ELECTRON: '1', VARIC_HOSTED_MONGODB_DIR: mongodbDir(dataDir) };
}

const inFlight = new Map();

/** { ok: true, dir, reason } or { ok: false, reason }. Never throws; calls at once share one download. */
function installMongodb(opts) {
  const dir = mongodbDir(opts.dataDir, opts.pin);
  if (!inFlight.has(dir)) inFlight.set(dir, install(dir, opts).finally(() => inFlight.delete(dir)));
  return inFlight.get(dir);
}

// `tarballUrl` replaces the feed's address (an unpackaged dev build, lib/ipc-hosted.js); the
// sha256 check is the same.
async function install(dir, { dataDir, releasesBase, tarballUrl, fetchFn = fetch, extractFn = defaultExtractFn, fsImpl = fs, pin = MONGODB }) {
  if (fsImpl.existsSync(path.join(dir, ...ENTRY))) return { ok: true, dir, reason: 'already installed' };
  if (!releasesBase && !tarballUrl) return { ok: false, reason: 'this build has no release feed to download the MongoDB server from' };
  // One fixed place per version, so what a killed attempt left is cleared by the next one.
  const partial = path.join(dataDir, 'hosted', `.mongodb-${pin.version}.partial`);
  try {
    fsImpl.rmSync(partial, { recursive: true, force: true });
    fsImpl.mkdirSync(partial, { recursive: true });
    const res = await fetchFn(tarballUrl || `${releasesBase.replace(/\/+$/, '')}/hosted/mongodb-mcp-server-${pin.version}.tgz`);
    if (!res || !res.ok) return { ok: false, reason: `download failed: HTTP ${res && res.status}` };
    const file = path.join(partial, 'server.tgz');
    fsImpl.writeFileSync(file, Buffer.from(await res.arrayBuffer()));
    if (sha256File(file, fsImpl) !== pin.sha256) return { ok: false, reason: 'download refused: its sha256 is not the pinned one' };
    const tree = path.join(partial, 'tree');
    fsImpl.mkdirSync(tree);
    await extractFn(file, tree, fsImpl);
    if (!fsImpl.existsSync(path.join(tree, ...ENTRY))) return { ok: false, reason: 'download refused: it holds no MongoDB server' };
    fsImpl.rmSync(dir, { recursive: true, force: true }); // a folder there without the server is no install
    fsImpl.renameSync(tree, dir);
    return { ok: true, dir, reason: 'installed' };
  } catch (e) {
    return { ok: false, reason: e && e.message ? e.message : String(e) };
  } finally {
    fsImpl.rmSync(partial, { recursive: true, force: true });
  }
}

module.exports = { MONGODB, mongodbDir, hostedEnv, installMongodb };
