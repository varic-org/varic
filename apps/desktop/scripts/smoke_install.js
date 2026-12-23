'use strict';
// For smoke_backend.js: what an INSTALLED app adds to the smoke.
//
//   SMOKE_RESOURCES=<dir>   the packaged layout. <dir> is an app's `Resources/` as
//                           scripts/assemble_resources.js (or electron-builder) lays it out;
//                           the adapter is run as `packaged`, so Python, the code and the UI
//                           must all come from <dir> and nothing from this checkout.
//   --fail=newer            the data was last used by a newer app: refused, untouched.
const crypto = require('crypto');
const fs = require('fs');
const path = require('path');
const { execFileSync } = require('child_process');

// Where the packaged layout puts what the smoke needs, or the reason it cannot be used.
function layout(resources) {
  const python = path.join(resources, 'py-runtime', 'bin', 'python3');
  const bin = path.join(resources, 'claude-cli', 'bin');
  if (!fs.existsSync(python) || !fs.existsSync(path.join(resources, 'py', 'backend', 'manage.py'))) {
    return { error: `smoke: ${resources} is not an assembled Resources folder (no py-runtime or no py/backend).` };
  }
  // A project on its own server runs its tickets on pi: an app without it cannot.
  const pi = path.join(resources, 'pi-cli', process.platform === 'win32' ? 'pi.exe' : 'pi');
  if (!fs.existsSync(pi)) {
    return { error: `smoke: ${resources} ships no pi (pi-cli/). Run scripts/bundle-pi.sh before assembling.` };
  }
  // The stand-in `claude` goes where the app looks for the bundled one; a real CLI there
  // would be overwritten, and then run.
  if (fs.existsSync(bin) && fs.readdirSync(bin).length) {
    return { error: `smoke: ${bin} holds real CLIs. Assemble with --skip claude-cli/bin.` };
  }
  return { python, bin, baseName: 'varic-desktop-backend' };
}

const PROBE = [
  'import json, sys, django',
  'django.setup()',
  'import config, core, devtools, agentbuilder, runner.main, host_agent.main, llm_core, credentials_core, gunicorn, faster_whisper',
  'mods = [config, core, devtools, agentbuilder, runner, host_agent, llm_core, credentials_core, django, gunicorn, faster_whisper]',
  'import host_agent.scan_unit',
  'personas = {n: bool(getattr(runner.main, "_%s_PERSONA" % n.upper())) for n in ("sherlock", "bughunter", "architect")}',
  'personas["auditor"] = bool(host_agent.scan_unit.persona())',
  'print(json.dumps({"path": sys.path, "files": [m.__file__ for m in mods], "exe": sys.executable, "personas": personas}))',
].join('\n');

// Every child came from the Resources folder, and so did every module the server imports.
function checkPackaged({ check, spawned, resources, repoRoot }) {
  const inside = (p) => typeof p === 'string' && (p === resources || p.startsWith(resources + path.sep));
  const children = spawned.filter((s) => s.args.some((a) => ['gunicorn', 'runner.main', 'host_agent.main', 'desktop_migrate'].includes(a)));
  check(`packaged: all ${children.length} children run the bundled Python, from the bundle, with the bundle as PYTHONPATH`,
    children.length >= 4 && children.every((s) => inside(s.command) && inside(s.env.PYTHONPATH) && (inside(s.cwd) || s.args.includes('runner.main'))),
    JSON.stringify(children.map((s) => [s.command, s.cwd, s.env.PYTHONPATH])));
  const runner = spawned.find((s) => s.args.includes('runner.main'));
  check('packaged: the runner finds the bundled pi on its PATH',
    (runner?.env.PATH || '').split(path.delimiter).includes(path.join(resources, 'pi-cli')), runner?.env.PATH);
  const server = spawned.find((s) => s.args.includes('gunicorn'));
  const seen = JSON.parse(execFileSync(server.command, ['-c', PROBE], { cwd: server.cwd, env: { ...server.env, PYTHONDONTWRITEBYTECODE: '1' } }).toString().trim().split('\n').pop());
  const entries = seen.path.filter(Boolean);
  check(`packaged: nothing on the server's sys.path is outside the bundle (${entries.length} entries)`,
    inside(seen.exe) && entries.every(inside) && !entries.some((p) => p.startsWith(repoRoot)), entries.join(' '));
  check(`packaged: the server's own code, the runner, the box agent, Django and the speech package are all imported from the bundle (${seen.files.length} modules)`,
    seen.files.every(inside), seen.files.filter((f) => !inside(f)).join(' '));
  // A runner that cannot read a persona skips that stage: tickets are delivered unreviewed.
  // The box agent carries the auditor's itself: without it no rulebook scan runs.
  const absent = Object.keys(seen.personas).filter((n) => !seen.personas[n]);
  check('packaged: the runner finds its three personas (sherlock, bughunter, architect) and the box agent its auditor',
    Object.keys(seen.personas).length === 4 && absent.length === 0, `not found: ${absent.join(' ')}`);
  check('packaged: the UI served is the bundle\'s', server.env.VARIC_FRONTEND_DIST === path.join(resources, 'py', 'frontend', 'dist'));
  check('packaged: the Python the shell named was not used (VARIC_BACKEND_PYTHON, VARIC_PYTHON)',
    spawned.every((s) => s.command !== process.env.VARIC_BACKEND_PYTHON && s.command !== process.env.VARIC_PYTHON));
}

const NEWER = 'Varic cannot start because its data was last used by a newer version of the app; install the newest Varic to open it (nothing was changed).';
const sha = (file) => crypto.createHash('sha256').update(fs.readFileSync(file)).digest('hex');

async function failNewer({ makeApp, check, spawned, python, dataDir: personal, shown }) {
  const first = makeApp();
  check('the app starts on a new data folder', (await first.startServices()).ok === true);
  await first.backend.loadUi(first.ctx);
  await first.stop();
  const dataDir = path.join(personal, 'backend');
  const db = path.join(dataDir, 'varic.sqlite3');
  // What a newer app leaves: one applied migration this code has no file for.
  execFileSync(python, ['-c', [
    'import sqlite3, sys',
    'c = sqlite3.connect(sys.argv[1])',
    'c.execute("INSERT INTO django_migrations (app, name, applied) VALUES (\'devtools\', \'9999_from_a_newer_app\', \'2030-01-01\')")',
    'c.commit(); c.close()',
  ].join('\n'), db], { env: { PATH: process.env.PATH, HOME: process.env.HOME } });
  const before = [sha(db), fs.readdirSync(dataDir).sort().join(' ')];
  spawned.length = 0;
  const app = makeApp();
  const res = await app.startServices();
  check('data last used by a newer app: the start is refused', res.ok === false && res.error === NEWER, JSON.stringify(res));
  await app.backend.loadUi(app.ctx);
  check('the window shows that one sentence', shown(app.win).includes(NEWER), shown(app.win));
  check('no server was started', app.supervisor === null && !spawned.some((s) => s.args.includes('gunicorn')));
  check('the database is byte-identical, and nothing was added beside it',
    sha(db) === before[0] && fs.readdirSync(dataDir).sort().join(' ') === before[1], fs.readdirSync(dataDir).sort().join(' '));
  return app;
}

module.exports = { layout, checkPackaged, failNewer };
