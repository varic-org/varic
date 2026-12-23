// Where the local backend's server comes from and what it is handed (./django.js starts it).
//
//   a source run     the checkout's `services/`, the Python named by VARIC_BACKEND_PYTHON,
//                    the UI built at apps/frontend/dist
//   a packaged app   all three from the app's own Resources (lib/hostenv.js): `py/` is
//                    `services/` flattened, `py-runtime/` the bundled CPython,
//                    `py/frontend/dist` the UI. Nothing of the machine's own Python, and no
//                    variable of whoever launched the app, picks any of it.
const fs = require('fs');
const path = require('path');

const hostenv = require('../hostenv');
const { hostedEnv } = require('../hosted');
const { hostedOrigin } = require('../cloudroutes');
const { childPath } = require('../spawnargs');

// Under the tether, which ends the server when this process's end of its stdin pipe
// closes — the app dying uncleanly must not leave a server listening.
// gunicorn needs fork and fcntl: on Windows the same server runs on waitress (config/serve_windows.py).
const SERVER_ARGS = process.platform === 'win32'
  ? ['-m', 'proc_core.tether', 'config.serve_windows']
  : ['-m', 'proc_core.tether', 'gunicorn', '-c', 'config/gunicorn_desktop.py', 'config.wsgi'];
// What Windows itself needs in a child: Python's sockets and random numbers read SYSTEMROOT.
const WINDOWS_ENV = ['SYSTEMROOT', 'WINDIR', 'USERPROFILE', 'APPDATA', 'LOCALAPPDATA', 'TEMP', 'TMP',
  'PATHEXT', 'COMSPEC', 'PROGRAMFILES', 'PROGRAMDATA'];
// What the launching shell may pass on. Everything else in `serverEnv` is set by the app.
const INHERITED = ['PATH', 'HOME', 'TMPDIR', 'LANG', ...(process.platform === 'win32' ? WINDOWS_ENV : [])];

// The Python import root. Packaged it is `Resources/py` (the bundle flattens services/* in
// there), stated and not probed for; a source run's is the checkout's `services/`.
function servicesRoot(ctx) {
  return ctx.packaged ? path.join(process.resourcesPath, 'py') : path.resolve(ctx.appRoot, '..', '..', 'services');
}

function paths(ctx) {
  const servicesDir = servicesRoot(ctx);
  const dataDir = path.join(ctx.dataDir, 'backend');
  return {
    servicesDir,
    backendDir: path.join(servicesDir, 'backend'),
    dataDir,
    dbPath: path.join(dataDir, 'varic.sqlite3'),
    frontendDist: ctx.packaged
      ? path.join(servicesDir, 'frontend', 'dist')
      : path.resolve(ctx.appRoot, '..', 'frontend', 'dist'),
    browsersPath: hostenv.browsersPath(ctx.packaged),
    pycacheDir: hostenv.pycacheDir(ctx.dataDir),
  };
}

// { python } or { error: one sentence }.
function python(ctx, env) {
  if (!ctx.packaged) {
    return env.VARIC_BACKEND_PYTHON
      ? { python: env.VARIC_BACKEND_PYTHON }
      : { error: 'Varic cannot start: VARIC_BACKEND_PYTHON is not set (the Python that has services/backend/requirements-desktop.txt installed).' };
  }
  const bundled = hostenv.bundledPython();
  const { backendDir } = paths(ctx);
  if (!fs.existsSync(bundled) || !fs.existsSync(path.join(backendDir, 'manage.py'))) {
    return { error: 'Varic cannot start: this copy of the app is incomplete (its own Python or server is missing). Install Varic again.' };
  }
  return { python: bundled };
}

// AN ALLOWLIST. `env` is read for the four INHERITED names and nothing else.
function serverEnv({ env, servicesDir, dataDir, pycacheDir, port, installSecret, hostToken, frontendDist, uiCacheDir, browsersPath, apiUrl, shellVersion, voiceToken, voiceTokenOrigin }) {
  const out = {};
  for (const name of INHERITED) if (env[name]) out[name] = env[name];
  return {
    ...out,
    PYTHONUNBUFFERED: '1',
    PYTHONPATH: servicesDir,
    PYTHONPYCACHEPREFIX: pycacheDir,
    DJANGO_SETTINGS_MODULE: 'config.settings_desktop',
    VARIC_DATA_DIR: dataDir,
    VARIC_PORT: String(port),
    VARIC_INSTALL_SECRET: installSecret,
    VARIC_HOST_TOKEN: hostToken,
    VARIC_FRONTEND_DIST: frontendDist,
    VARIC_UI_CACHE_DIR: uiCacheDir,
    // The MCP servers it runs itself (MongoDB's), on this app's own Node (lib/hosted.js).
    ...hostedEnv(dataDir),
    // The hosted server (in-app feedback is forwarded there), and which shell this is: the
    // server serves a cached UI bundle only when it is this shell's.
    ...(apiUrl ? { VARIC_URL: apiUrl } : {}),
    VARIC_SHELL_VERSION: String(shellVersion || ''),
    // The hosted server's shared voice/feedback token (lib/buildconfig.js): sent as
    // X-Voice-Token with forwarded feedback, and popped from the environment at boot. The
    // server alone gets it — never a runner, never the box agent, never a log line. It is the
    // build's default server's token: on any other server it is not passed at all, and the
    // server checks the same again before it forwards (settings_desktop.py).
    ...(voiceToken && apiUrl && hostedOrigin(apiUrl) === voiceTokenOrigin ? { VOICE_TOKEN: voiceToken, VOICE_TOKEN_ORIGIN: voiceTokenOrigin } : {}),
    // A packaged app's own Chromium (chat's "make a PDF", services/llm_core/browser.py).
    // A source run names none and Playwright looks where it always does.
    ...(browsersPath ? { PLAYWRIGHT_BROWSERS_PATH: browsersPath } : {}),
  };
}

// The PATH of everything that may start `claude` — the server (a chat turn), the box agent
// and the runners: the bundled CLI first, so one CLI serves all three.
function cliPath(ctx, existingPath) {
  return childPath({ existingPath, claudeBinDir: hostenv.claudeBinDir(ctx.packaged), userPathDeps: hostenv.userPathDeps(ctx.packaged) });
}

module.exports = { SERVER_ARGS, INHERITED, WINDOWS_ENV, servicesRoot, paths, python, serverEnv, cliPath };
