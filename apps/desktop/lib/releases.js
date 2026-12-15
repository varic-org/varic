// The desktop release feed's shape, shared by the app and the release scripts (release-ui.mjs).
//
// Every release is published twice: under the feed's root (the stable names new installs get,
// version.json, shell-manifest.json — "latest") and under `v/<version>/` (each platform's file
// and that version's shell-manifest.json, never overwritten). `releases.json` at the root lists
// every version ever published there, newest first, so a person whose company server is on an
// older version can find the app that matches it (distribution/versions.html), and a server can
// serve `v/<its version>/shell-manifest.json` as its own feed: never newer than itself.
//
// Electron-free.
const { compareVersions } = require('./ota');

/** Platform key -> the versioned file name its build job gives it (desktop-release.yml), for the
 *  lane's artifact name `a` (lib/environments.js `identityFor`: `varic`, or `varic-uat`).
 *  infra/scripts/release.sh's RELEASE_FILES table names the same files. */
const PLATFORMS = {
  'macos-arm64': (v, a) => `${a}-${v}-arm64.dmg`,
  'macos-x64': (v, a) => `${a}-${v}-x64.dmg`,
  'linux-x64': (v, a) => `${a}-${v}-x86_64.AppImage`,
  'linux-arm64': (v, a) => `${a}-${v}-arm64.AppImage`,
  'windows-x64': (v, a) => `${a}-${v}-x64-setup.exe`,
};

/** This machine's platform key, or null where no build exists. */
function platformKey(platform = process.platform, arch = process.arch) {
  const os = { darwin: 'macos', linux: 'linux', win32: 'windows' }[platform];
  const key = `${os}-${arch}`;
  return os && Object.hasOwn(PLATFORMS, key) ? key : null;
}

const versionDir = (version) => `v/${version}`;

/** `index` (a parsed releases.json, or null for none yet) with `entry` added. A version already
 *  listed is replaced, but keeps its date when its files are the same: re-running a release
 *  that stopped half-way writes byte-identical JSON. Throws on an index of another shape, so a
 *  release never overwrites a history it could not read. */
function addRelease(index, entry) {
  if (index !== null && !(index && Array.isArray(index.releases))) throw new Error('releases.json is not { releases: [...] }');
  const releases = index ? index.releases : [];
  const old = releases.find((r) => r && r.version === entry.version);
  const same = old && JSON.stringify(old.files) === JSON.stringify(entry.files);
  const next = { version: entry.version, date: same ? old.date : entry.date, files: entry.files };
  const rest = releases.filter((r) => r !== old);
  return { releases: [next, ...rest].sort((a, b) => compareVersions(String(b.version).split(/[-+]/)[0], String(a.version).split(/[-+]/)[0])) };
}

module.exports = { PLATFORMS, platformKey, versionDir, addRelease };
