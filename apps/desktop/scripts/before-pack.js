// electron-builder beforePack hook: ensure the bundled CPython runtime and the bundled
// agent CLIs exist before the app is packed. The bundle scripts are idempotent — they no-op
// if their build output already exists (set FORCE_BUNDLE=1 to rebuild). Also bakes the
// build-time config (the environment lane, the voice/feedback token) into a bundled module the packaged app loads at
// startup — runs before the pack step copies lib/** into the asar.
const { execFileSync } = require('child_process');
const fs = require('fs');
const path = require('path');
const { identityFor, laneNames, resolveEnvironment } = require('../lib/environments');

// Write lib/build-config.generated.js (gitignored) from the build env: the packaged app is
// launched from Finder with a stripped env, so what the build knows must travel in a file.
function bakeBuildConfig(libDir, env = process.env) {
  // Which hosted server the shipped app talks to (cloud projects, the update feeds). A
  // packaged build cannot read an env var, so this is the ONLY channel — and it is a
  // HARD requirement, not a default: guessing would mean shipping customers at
  // whichever host happened to be the fallback, which is exactly what used to happen.
  const laneName = env.VARIC_ENV || '';
  if (!laneName) {
    throw new Error(
      'before-pack: VARIC_ENV is unset. A packaged build must name its environment '
      + `(one of: ${laneNames().join(', ')}). Refusing to bake a build with no backend.`
    );
  }
  if (laneName === 'local') {
    throw new Error(
      "before-pack: VARIC_ENV=local cannot be packaged — it points at http://localhost:5175, "
      + 'which exists only on a developer machine.'
    );
  }
  // Throws on an unknown name AND on a lane whose host is not in the build env: the
  // resolved row is what gets baked, because the shipped app cannot resolve a name.
  const lane = resolveEnvironment(laneName, env);
  // The shared voice/feedback token the app's server presents to the hosted one when it
  // forwards in-app feedback. Extractable from the shipped app by design (casual-abuse
  // guard, not a real secret). Empty → feedback from this build is refused by hosted.
  // Only a build WITH a default server bakes one: it is that server's token, sent nowhere
  // else. A build with none (production asks on first launch) would only publish it.
  const voiceToken = lane.apiUrl ? (env.VOICE_TOKEN || '') : '';
  // The bundle id, for the MDM read (lib/buildconfig.js `readAppId`): the shipped package.json
  // has no `build` key left to read it from.
  const { appId } = identityFor(lane.env);
  const body = '// GENERATED at build time by scripts/before-pack.js — do NOT edit or commit.\n'
    + `module.exports = ${JSON.stringify({ voiceToken, env: lane.env, apiUrl: lane.apiUrl, otaBase: lane.otaBase, label: lane.label, appId })};\n`;
  const out = path.join(libDir, 'build-config.generated.js');
  fs.writeFileSync(out, body);
  return { out, voiceToken, env: lane.env, apiUrl: lane.apiUrl };
}

exports.bakeBuildConfig = bakeBuildConfig;

// The electron-builder config for a lane (electron-builder.config.js, which every dist script
// names): package.json's `build` with the lane's identity (lib/environments.js `identityFor`)
// applied. Production's identity IS package.json's, so its config comes back unchanged.
// `extraMetadata.productName` lands in the shipped package.json, which is where Electron reads
// the app name that userData, the single-instance lock and the keychain item are keyed on.
function builderConfig(build, lane) {
  const id = identityFor(lane);
  if (id === identityFor('production')) return build;
  const named = (artifactName) => artifactName.replace(/^varic-/, `${id.artifact}-`);
  return {
    ...build,
    appId: id.appId,
    productName: id.productName,
    extraMetadata: { ...build.extraMetadata, productName: id.appName },
    protocols: [{ name: id.productName, schemes: [id.scheme] }],
    dmg: { ...build.dmg, artifactName: named(build.dmg.artifactName) },
    nsis: { ...build.nsis, artifactName: named(build.nsis.artifactName) },
    linux: { ...build.linux, executableName: id.artifact, artifactName: named(build.linux.artifactName) },
  };
}

exports.builderConfig = builderConfig;

// The agent CLIs the packaged app must be able to spawn. All land in the SAME
// bundled bin dir, which extraResources ships and lib/spawnargs.js PREPENDS to
// every child's PATH — so the worker resolves them without the user having node,
// claude or codex installed at all.
//
// This is a HARD gate, not a warning. A .dmg that ships without `claude` cannot
// run a single ticket, and one without `codex` fails every ticket of a
// project on that harness with a spawn error the user has no way to fix. Both
// failures are invisible until a customer hits them, so the build must refuse instead.
const BUNDLED_CLIS = ['claude', 'codex'];
// pi (Gemini, a project on the user's own server, and agents) is a folder -- a binary and the assets
// it reads beside itself -- so it ships as its own dir, build/pi-cli (scripts/bundle-pi.sh),
// with the rg and fd its grep and find tools run.
const PI_DIR = path.join(__dirname, '..', 'build', 'pi-cli');
// mise installs the runtimes a repository declares (R743), off every PATH (scripts/bundle-mise.sh).
const MISE_DIR = path.join(__dirname, '..', 'build', 'mise');

// Each CLI's pin, from infra/scripts/cli_versions.env — the file every plane reads. A bundled
// binary that runs but reports another version is refused like one that does not run: the
// cloud and the boxes run the pin, so the app must too.
const CLI_VERSIONS = path.join(__dirname, '..', '..', '..', 'infra', 'scripts', 'cli_versions.env');
const PIN_KEYS = { claude: 'CLAUDE_VERSION', codex: 'CODEX_VERSION', pi: 'AGENT_PI_VERSION', rg: 'AGENT_RG_VERSION', fd: 'AGENT_FD_VERSION', mise: 'MISE_VERSION' };

function cliPins(file = CLI_VERSIONS) {
  const vars = {};
  for (const [, k, v] of fs.readFileSync(file, 'utf8').matchAll(/^([A-Z_]+)="([^"]*)"$/gm)) vars[k] = v;
  return Object.fromEntries(Object.entries(PIN_KEYS).map(([name, key]) => {
    if (!vars[key]) throw new Error(`before-pack: ${file} has no ${key}`);
    return [name, vars[key]];
  }));
}

exports.cliPins = cliPins;

// On Windows the bundle scripts stage `<name>.exe` (CreateProcess resolves an image by its
// extension: lib/hostenv.js `bundledCmd`), and a Windows binary finds its own DLLs through
// SystemRoot and system32 — the PATH=/usr/bin that proves self-containment on macOS and
// Linux makes a self-contained .exe look broken there. Same two environments as
// `clean_env_run` in bundle-*.sh.
function cleanRun(platform, env) {
  if (platform !== 'win32') return { exe: '', env: { PATH: '/usr/bin' } };
  const root = env.SYSTEMROOT || env.SystemRoot || 'C:\\Windows';
  return { exe: '.exe', env: { SYSTEMROOT: root, PATH: path.win32.join(root, 'System32') } };
}

// Executables a CLI spawns from its own dir, so they ship beside it. codex runs every tool
// call through codex-code-mode-host; without it each call fails ("failed to spawn code-mode
// host") while the turn still reports success. It has no --version, so --help proves it runs.
const SIDECARS = { codex: ['codex-code-mode-host'] };

function assertBundledClis(binDir, platform = process.platform, env = process.env, pins = cliPins(), names = BUNDLED_CLIS) {
  const clean = cleanRun(platform, env);
  const missing = [];
  const checks = names.flatMap((name) => [[name, '--version'], ...(SIDECARS[name] || []).map((s) => [s, '--help'])]);
  for (const [name, flag] of checks) {
    const bin = path.join(binDir, name + clean.exe);
    if (!fs.existsSync(bin)) { missing.push(`${name} (no file at ${bin})`); continue; }
    try {
      // Run it the way the packaged app will: clean env, no system node on PATH.
      const out = execFileSync(bin, [flag], {
        env: clean.env, encoding: 'utf8', timeout: 30000,
      }).trim().split('\n')[0];
      console.log(`==> bundled ${name}: ${out}`);
      // A whole word, so a pin of 2.1.29 does not pass a 2.1.292.
      if (flag === '--version' && !out.split(/\s+/).includes(pins[name])) missing.push(`${name} (reports "${out}", the pin is ${pins[name]})`);
    } catch (err) {
      missing.push(`${name} (present but did not run: ${err.message.split('\n')[0]})`);
    }
  }
  if (missing.length) {
    throw new Error(
      'before-pack: refusing to package without a working bundled CLI —\n  '
      + missing.join('\n  ')
      + '\nRun: FORCE_BUNDLE=1 bash apps/desktop/scripts/bundle-<name>.sh'
    );
  }
}

exports.assertBundledClis = assertBundledClis;
exports.PI_DIR = PI_DIR;
exports.MISE_DIR = MISE_DIR;

// The bash that runs the bundle scripts. On Windows that must be Git Bash: the scripts are
// written for it (`uname` = MINGW…), and `C:\\Windows\\System32\\bash.exe` is the WSL launcher,
// which runs them in a Linux that is not this machine (or fails: no distribution installed).
// So take the first bash.exe on PATH that is not Windows' own; a bare `bash` otherwise.
function bashCommand(platform = process.platform, env = process.env, exists = fs.existsSync) {
  if (platform !== 'win32') return 'bash';
  const windows = (env.SYSTEMROOT || env.SystemRoot || 'C:\\Windows').toLowerCase();
  const dirs = (env.PATH || env.Path || '').split(';').filter((d) => d && !d.toLowerCase().startsWith(windows));
  return dirs.map((d) => path.win32.join(d, 'bash.exe')).find((f) => exists(f)) || 'bash';
}

exports.bashCommand = bashCommand;

exports.default = async function beforePack() {
  const bash = bashCommand();
  for (const name of ['bundle-python.sh', 'bundle-claude.sh', 'bundle-codex.sh', 'bundle-pi.sh', 'bundle-mise.sh']) {
    execFileSync(bash, [path.join(__dirname, name)], { stdio: 'inherit' });
  }
  assertBundledClis(path.join(__dirname, '..', 'build', 'claude-cli', 'bin'));
  assertBundledClis(PI_DIR, process.platform, process.env, cliPins(), ['pi', 'rg', 'fd']);
  assertBundledClis(MISE_DIR, process.platform, process.env, cliPins(), ['mise']);
  const { voiceToken, env, apiUrl } = bakeBuildConfig(path.join(__dirname, '..', 'lib'));
  console.log(`==> Baked environment: ${env} (API ${apiUrl || 'none (asks on first launch)'})`);
  if (voiceToken) {
    console.log('==> Baked voice token into lib/build-config.generated.js');
  } else if (!apiUrl) {
    console.log('==> No voice token baked: this build has no default server to present it to.');
  } else {
    console.warn('⚠  VOICE_TOKEN unset — baked an EMPTY voice token. In-app feedback from this build '
      + 'will be refused by the hosted server. Set VOICE_TOKEN to fix.');
  }
};
