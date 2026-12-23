// The PATH every child gets. No Electron imports, no side effects — unit-testable under
// `node --test`.

const path = require('path');

// A packaged desktop child is spawned from Finder, so it inherits the stripped
// macOS GUI PATH (/usr/bin:/bin:/usr/sbin:/sbin). The user's node/npm (nvm/brew)
// are NOT on that PATH, so a project's `npm run build` — run by an agent on this
// computer — fails with FileNotFoundError. varic bundles what it OWNS
// (claude, python) but CANNOT bundle "the right node" for an arbitrary user repo,
// so the child must discover the user's own login-shell PATH.
//
// resolveUserPath returns the user's PATH segments. On darwin it runs the login
// shell once (`$SHELL -lic 'echo $PATH'` — the standard fix-path-for-mac trick),
// guarded by a marker so a login banner can't corrupt the value. On failure or a
// non-darwin platform it falls back to the common toolchain dirs. Deps are
// INJECTED (shell/execFileSync/platform/homedir/fs) so this stays pure + the unit
// tests never spawn a real shell.
function resolveUserPath({ shell, execFileSync, platform, homedir, fs } = {}) {
  const MARKER = '__VARIC_PATH__:';
  if (platform === 'darwin' && shell && execFileSync) {
    try {
      const out = execFileSync(shell, ['-lic', `echo ${MARKER}"$PATH"`], {
        encoding: 'utf8', timeout: 5000,
      });
      const i = out.lastIndexOf(MARKER);
      if (i >= 0) {
        const line = out.slice(i + MARKER.length).split('\n')[0].trim();
        const segs = line.split(':').filter(Boolean);
        if (segs.length) return segs;
      }
    } catch { /* fall through to the static fallback */ }
  }

  const dirs = ['/opt/homebrew/bin', '/usr/local/bin'];
  if (homedir) {
    dirs.push(`${homedir}/.local/bin`);
    if (fs) {
      try {
        const nvmRoot = `${homedir}/.nvm/versions/node`;
        const versions = fs.readdirSync(nvmRoot)
          .filter((d) => /^v\d+\.\d+\.\d+/.test(d))
          .sort(compareNodeVersion);
        if (versions.length) dirs.push(`${nvmRoot}/${versions[0]}/bin`);
      } catch { /* no nvm — skip */ }
    }
  }
  return dirs;
}

// Descending semver-ish sort of `vX.Y.Z` dir names — newest first.
function compareNodeVersion(a, b) {
  const pa = a.replace(/^v/, '').split('.').map(Number);
  const pb = b.replace(/^v/, '').split('.').map(Number);
  for (let i = 0; i < 3; i++) {
    if ((pb[i] || 0) !== (pa[i] || 0)) return (pb[i] || 0) - (pa[i] || 0);
  }
  return 0;
}

// Join prepend dirs + existing PATH + append dirs into one PATH (';' on Windows, where every
// dir holds a ':'), first occurrence of each dir wins (dedup), empties dropped.
function mergePath(prependDirs, existingPath, appendDirs, sep = path.delimiter) {
  const seen = new Set();
  const push = (dir) => { if (dir && !seen.has(dir)) seen.add(dir); };
  (prependDirs || []).forEach(push);
  (existingPath || '').split(sep).forEach(push);
  (appendDirs || []).forEach(push);
  return Array.from(seen).join(sep);
}

// Build the child PATH: bundled claudeBinDir stays PREPENDED (bundled claude must
// win over any system claude), then the current PATH, then the user's discovered
// login-shell PATH appended so the project's own node/npm resolve.
// The bundled pi is a folder of its own (scripts/bundle-pi.sh), two levels up from the CLI bin
// dir: Resources/claude-cli/bin -> Resources/pi-cli, and build/claude-cli/bin -> build/pi-cli.
const piDirFor = (claudeBinDir) => path.join(claudeBinDir, '..', '..', 'pi-cli');

function childPath({ existingPath, claudeBinDir, userPathDeps }) {
  const userSegs = resolveUserPath(userPathDeps);
  const prepend = claudeBinDir ? [claudeBinDir, piDirFor(claudeBinDir)] : [];
  return mergePath(prepend, existingPath, userSegs);
}

module.exports = { resolveUserPath, mergePath, childPath };
