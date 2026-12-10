// Pure spawn-arg construction for the runner child, and the PATH every child gets.
// No Electron imports, no side effects — unit-testable under `node --test`.
//
// The runner's cwd is the varic source root (the dir containing the `runner/` package), so
// `python -m runner.main` resolves. repoRoot is the USER's project the runner operates on
// (VARIC_LOCAL_REPO), which is a different folder.

const path = require('path');

// A packaged desktop child is spawned from Finder, so it inherits the stripped
// macOS GUI PATH (/usr/bin:/bin:/usr/sbin:/sbin). The user's node/npm (nvm/brew)
// are NOT on that PATH, so a project's `npm run build` — run by the runner during
// a stream sync — fails with FileNotFoundError. varic bundles what it OWNS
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

// Runs the local runner holds at once -- a box's (services/backend/devtools/host_demand.py).
const MAX_CONCURRENCY = 2;

// What a Claude CLI reads its login from.
const MODEL_ENV = ['ANTHROPIC_API_KEY', 'ANTHROPIC_AUTH_TOKEN', 'ANTHROPIC_BASE_URL', 'CLAUDE_CODE_OAUTH_TOKEN'];

function runnerSpawn({ python, port, token, repoRoot, sourceRoot, pycacheDir, claudeBinDir, debug, userPathDeps }) {
  if (!python) throw new TypeError('runnerSpawn: python is required');
  if (!port) throw new TypeError('runnerSpawn: port is required');
  if (!token) throw new TypeError('runnerSpawn: token is required');
  if (!repoRoot) throw new TypeError('runnerSpawn: repoRoot is required');
  if (!sourceRoot) throw new TypeError('runnerSpawn: sourceRoot is required');

  const env = {
    ...process.env,
    VARIC_LOCAL_REPO: repoRoot,
    VARIC_RUN_DB: '0',
    // Streams REQUIRE base-branch mode: a stream's tickets run on its durable
    // branch (runner/stream-<id>), which the runner only honors when BASE_BRANCH=1
    // (main.py `use_base_branch`). Without this the local runner ignores the stream
    // branch and runs every stream ticket on a classic runner/job-N branch, so the
    // stream branch is never created and ship finds nothing. The cloud runner
    // always ran this way — the local runner must match
    // or streams silently don't work in the desktop app. General tickets are
    // unaffected (they have no server base_branch, so they still get job branches).
    VARIC_BASE_BRANCH: '1',
    PYTHONUNBUFFERED: '1',
    PYTHONPATH: sourceRoot,
    ...(pycacheDir ? { PYTHONPYCACHEPREFIX: pycacheDir } : {}),
  };
  // The runner executes untrusted customer-repo code (npm build scripts, the claude agent,
  // git/gh), and it starts from the whole of process.env. No model credential of the shell
  // that launched the app may reach it — a key exported there would pay for a local
  // project's ticket. The project's own credential arrives through the runner's credential
  // fetch.
  for (const name of MODEL_ENV) delete env[name];
  // Nor the hosted server's shared voice/feedback token, should a shell export it.
  delete env.VOICE_TOKEN;
  if (debug) env.VARIC_DEBUG = '1';

  // The runner invokes `claude` as a bare PATH command. When packaged we ship a
  // self-contained native binary (desktop/scripts/bundle-claude.sh) and prepend
  // its dir so the runner resolves the bundled claude, never the system one. In
  // dev, claudeBinDir is undefined and the system `claude` on PATH is used. Also
  // append the user's login-shell PATH so a stream sync's `npm run build` finds
  // the project's own node/npm (nvm/brew) — absent from the stripped GUI PATH.
  if (claudeBinDir || userPathDeps) {
    env.PATH = childPath({ existingPath: env.PATH, claudeBinDir, userPathDeps });
  }

  return {
    command: python,
    // Under the tether, which ends the runner when this process's end of its stdin pipe closes.
    // Two runs at once, as a box holds (host_demand.MAX_CONCURRENCY).
    args: ['-m', 'runner.tether', 'runner.main', 'start', '--token', token, '--base-url', `http://127.0.0.1:${port}`,
      '--max-concurrency', String(MAX_CONCURRENCY)],
    env,
    cwd: sourceRoot,
  };
}

module.exports = { MAX_CONCURRENCY, MODEL_ENV, runnerSpawn, resolveUserPath, mergePath, childPath };
