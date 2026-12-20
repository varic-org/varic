// Which Varic server this app talks to. The ONLY module that decides it; everything else reads
// the row it produces off ctx (`ctx.apiUrl` is its canonical origin, and the team page —
// cloudview, cloudgate, workspaces — locks to `hostedOrigin(ctx.apiUrl)`).
//
// One server at a time, picked once per launch, before `ready`, because it picks the profile dir
// (lib/devdata.js `serverDir`): every server has its own cookies, sign-in, config, install
// secret, UI cache and SQLite database. Resolution, first valid wins:
//   1. MDM       — an organisation's managed setting (lib/server-mdm.js). It LOCKS the server:
//                  no switching, and a value that is set but unusable is an error, not a fallback.
//   2. stored    — `<base>/server.json`, written only by a switch the user confirmed.
//   3. default   — the build's own server (the baked lane packaged, VARIC_ENV's lane from source).
//                  The public (production) app has none: with nothing stored it is on NO server,
//                  and asks for one (`needsServer`; lib/serverchoose.js `welcome`).
// No environment variable is a source: a packaged app's server is never ambient state.
//
// A switch writes server.json and relaunches. Swapping at runtime would mean rebuilding the
// session partition, the local backend, the OTA caches, the team pass and every handler that
// captured ctx at install — a relaunch is correct by construction.
//
// Electron-free: `dialog`, the relaunch and `fetch` arrive as arguments.
const fs = require('fs');
const path = require('path');
const { hostedOrigin, parse, NEW_WORKSPACE_PATH } = require('./cloudroutes');
const { withOtaUrls } = require('./environments');
const { isOrigin } = require('./deeplink');

const FILE = 'server.json';
const VERSION_TIMEOUT_MS = 5000;
const VERSION_MAX_BYTES = 16 * 1024;
const NAME_MAX = 120; // Workspace.name's on the server
const RESUME_MS = 10 * 60 * 1000;
const LOOPBACK = new Set(['localhost', '127.0.0.1']);

// `*.localhost` is this machine too (Chromium resolves it to loopback).
const isLoopback = (host) => LOOPBACK.has(host) || host.endsWith('.localhost');

/** A server origin the app may talk to, or null: exactly as written, https, a DNS-shaped
 *  lowercase host (no trailing dot, no `_`, no empty or hyphen-edged label), a real port, no IP
 *  literal, at most 200 characters. THIS MACHINE (localhost, 127.0.0.1, also over plain http)
 *  only with `local` — an app run from source. A packaged app never talks to a loopback server:
 *  otherwise any web page could have it probe this computer's ports with a `connect` link. */
function validOrigin(raw, { local = false } = {}) {
  if (typeof raw !== 'string' || !isOrigin(raw)) return null;
  const origin = hostedOrigin(raw);
  if (!origin || origin !== raw) return null;
  const host = new URL(origin).hostname;
  if (isLoopback(host)) return local ? origin : null;
  return /^\d+(\.\d+){3}$/.test(host) ? null : origin;
}

/** An administrator's spelling made canonical: trimmed, one trailing slash dropped, the host
 *  lowercased and a default port dropped (`URL.origin`). Anything with a path, query, fragment
 *  or userinfo stays invalid. */
function canonical(raw, opts) {
  if (typeof raw !== 'string') return null;
  const text = raw.trim().replace(/\/$/, '');
  const url = parse(text);
  if (!url || url.username || url.password || url.search || url.hash || !['', '/'].includes(url.pathname)) return null;
  return validOrigin(url.origin, opts);
}

const hostOf = (origin) => new URL(origin).host;
const isoOrNull = (at) => (typeof at === 'string' && !Number.isNaN(Date.parse(at)) ? new Date(at).toISOString() : null);

function readStore(baseDir) {
  try {
    const data = JSON.parse(fs.readFileSync(path.join(baseDir, FILE), 'utf8'));
    return data && typeof data === 'object' && !Array.isArray(data) ? data : {};
  } catch {
    return {};
  }
}

/** The history in server.json, malformed entries dropped: `{ origin, at, hidden }` each.
 *  Written back with loopback entries kept; READ (`list`) with this launch's rule. */
function history(store, local = true) {
  return (Array.isArray(store.servers) ? store.servers : [])
    .filter((s) => s && typeof s === 'object' && validOrigin(s.origin, { local }))
    .map((s) => ({ origin: s.origin, at: isoOrNull(s.at), hidden: s.hidden === true }));
}

// Atomic: a crash mid-write must not leave a half file that sends the next launch to the default.
function writeStore(baseDir, data) {
  fs.mkdirSync(baseDir, { recursive: true });
  const tmp = path.join(baseDir, `${FILE}.${process.pid}.tmp`);
  fs.writeFileSync(tmp, JSON.stringify(data, null, 2), { mode: 0o600 });
  fs.renameSync(tmp, path.join(baseDir, FILE));
}

const entry = ({ origin, at, hidden }) => (hidden ? { origin, at, hidden } : { origin, at });

/** Record `origin` as the chosen server: the next launch opens on it. `servers` is every one
 *  ever used, with when; a `hidden` one (Forget) is shown again once it is chosen again.
 *  `resume`: the name of the workspace being made when the change was asked (`takeResume`). */
function remember(baseDir, origin, via, now = new Date(), resume = undefined) {
  const store = readStore(baseDir);
  const at = now.toISOString();
  const servers = history(store).filter((s) => s.origin !== origin).map(entry);
  writeStore(baseDir, { origin, via, at, servers: [{ origin, at }, ...servers], resume });
}

/** A workspace name a page sent: trimmed ('' when blank), or null when it is not one. */
function workspaceName(raw) {
  if (typeof raw !== 'string') return null;
  const name = raw.trim();
  return [...name].length > NAME_MAX || /[\p{Cc}\p{Cs}]/u.test(name) ? null : name;
}

/** Is a `takeResume` waiting? This computer's page is what that launch is for. */
const hasResume = (baseDir) => readStore(baseDir).resume !== undefined;

/** This computer's page the confirmed server change was asked from, or null. Once: it is off
 *  the disk before it is answered, and one whose relaunch never came is too old to use. */
function takeResume(baseDir, now = new Date()) {
  const { resume, ...store } = readStore(baseDir);
  if (resume === undefined) return null;
  try { writeStore(baseDir, store); } catch { return null; }
  const name = workspaceName(resume);
  const age = now - Date.parse(store.at);
  if (name === null || !(age >= 0 && age < RESUME_MS)) return null;
  return `${NEW_WORKSPACE_PATH}?kind=team${name ? `&name=${encodeURIComponent(name)}` : ''}`;
}

/** Put a server in the history without choosing it: an MDM server, so it stays listed (and can
 *  be switched back to) once the policy is gone. */
function recordUsed(baseDir, origin, now = new Date()) {
  const store = readStore(baseDir);
  const servers = history(store);
  if (servers.some((s) => s.origin === origin)) return;
  writeStore(baseDir, { ...store, servers: [...servers.map(entry), { origin, at: now.toISOString() }] });
}

/**
 * This launch's server row: the default lane row's shape (`withOtaUrls`) plus `origin` (also its
 * `apiUrl`, canonical), `host`, `isDefault`, `locked`, `via`, `defaultOrigin`, `releasesBase`
 * and, for an unusable MDM value, `error`. The default keeps its own OTA feed (its otaBase need
 * not be `<origin>/desktop`); any other server's updates come from `<origin>/desktop`, where it
 * serves its own signed manifests. A server is named by its host, whichever lane built the app.
 *
 * No server (no MDM, nothing stored, no default): `origin` null, `via` 'none', unlocked and no
 * error — the app asks for one, and takes the build's own app updates. `local` (not `packaged`) is whether a loopback server is allowed.
 */
function resolve({ baseDir, fallback, managed = '', packaged = true, log = () => {} }) {
  const defaultOrigin = fallback.apiUrl ? hostedOrigin(fallback.apiUrl) : null;
  const local = !packaged;
  // The build's own release feed, whichever server is chosen: where the version block's
  // download link goes (lib/versiongate.js downloadUrl). Never an update feed.
  const base = { defaultOrigin, local, releasesBase: fallback.otaBase || null };
  if (typeof managed === 'string' && managed.trim()) {
    const fromMdm = canonical(managed, { local });
    if (!fromMdm) {
      const shown = JSON.stringify(managed.trim().slice(0, 200));
      log(`server: the managed server ${shown} is not an https server address; the app stays locked and talks to no server`);
      return {
        ...withOtaUrls('server', { apiUrl: null, otaBase: null, label: '' }),
        ...base, origin: null, host: '', isDefault: false, locked: true, via: 'mdm',
        error: `Your organisation set this app's server to ${shown}, which is not an https server address. Ask your IT team to correct it.`,
      };
    }
    return row(fromMdm, fallback, { ...base, locked: true, via: 'mdm' });
  }
  const store = readStore(baseDir);
  const stored = validOrigin(store.origin, { local });
  if (store.origin && !stored) log(`server: ${FILE} names ${JSON.stringify(String(store.origin).slice(0, 200))}, not a server address; ignored`);
  const origin = stored || defaultOrigin;
  return row(origin, fallback, { ...base, locked: false, via: stored ? String(store.via || 'stored') : origin ? 'default' : 'none' });
}

function row(origin, fallback, facts) {
  const isDefault = !!origin && origin === facts.defaultOrigin;
  // On no server the app updates itself whole, from the build's own feed: a newer page alone
  // could ask this app's own backend for what it does not have.
  const lane = isDefault ? fallback
    : origin ? withOtaUrls('server', { apiUrl: origin, otaBase: `${origin}/desktop`, label: hostOf(origin) })
      : { ...fallback, uiManifestUrl: null };
  return {
    ...lane,
    // Any other server's own download page (`/download`): the app of ITS version, for each platform.
    ...(isDefault || !origin ? {} : { downloadPageUrl: `${origin}/download` }),
    apiUrl: origin,
    ...facts,
    origin,
    host: origin ? hostOf(origin) : '',
    isDefault,
  };
}

/** On no server, and free to pick one: the window asks for it (lib/serverchoose.js `welcome`).
 *  A broken managed value is no server too, but locked: it shows the policy's sentence. */
const needsServer = (server) => !server.origin && !server.locked;

/** The signed shell manifest a launch on `server` asks for a newer app. The build's default, and
 *  an app on no server, keep the build's own feed; any other server hosts no app, so its feed is Varic's release of exactly that
 *  server's version (`<releasesBase>/v/<version>/shell-manifest.json`, infra/scripts/release.sh):
 *  the app updates to what its server runs, never past it. Null while that version is unknown. */
function shellFeed(server, serverVersion) {
  if (server.isDefault || needsServer(server)) return server.shellManifestUrl;
  if (!/^https:\/\//i.test(server.releasesBase || '') || !/^\d+\.\d+\.\d+[\w.+-]*$/.test(serverVersion || '')) return null;
  return `${server.releasesBase.replace(/\/+$/, '')}/v/${serverVersion}/shell-manifest.json`;
}

const nameOf = (origin) => (origin ? hostOf(origin) : '');

/** What the page is told about the server: no URL beyond the origin, no token. */
function describe(server) {
  return { origin: server.origin, host: server.host, locked: server.locked, ...(server.error ? { error: server.error } : {}) };
}

/** The servers this computer has used, current first, the default (if any) always listed, hidden ones not. */
function list(baseDir, server) {
  const rows = history(readStore(baseDir), server.local);
  const seen = new Set();
  const out = [];
  const add = (origin) => {
    if (!origin || seen.has(origin)) return;
    seen.add(origin);
    const used = rows.find((s) => s.origin === origin);
    out.push({ origin, host: hostOf(origin), current: origin === server.origin, isDefault: origin === server.defaultOrigin, at: used ? used.at : null });
  };
  add(server.origin);
  for (const s of rows) if (!s.hidden) add(s.origin);
  add(server.defaultOrigin);
  return out;
}

/** Forget a server used before: hidden from `list`, its profile and data kept on this
 *  computer; choosing it again (`remember`) shows it again. Not the current, the default, or
 *  any under MDM. Answers `{ ok }` or `{ ok: false, error }`, and writes nothing on a refusal. */
function forget(baseDir, server, raw) {
  if (server.locked) return { ok: false, error: LOCKED };
  if (raw === server.origin) return { ok: false, error: "You're using this server." };
  if (server.defaultOrigin && raw === server.defaultOrigin) return { ok: false, error: 'This server is always listed.' };
  const store = readStore(baseDir);
  const servers = history(store);
  if (!validOrigin(raw, { local: server.local }) || !servers.some((s) => s.origin === raw)) return { ok: false, error: 'That is not a server this app has used.' };
  writeStore(baseDir, { ...store, servers: servers.map((s) => entry(s.origin === raw ? { ...s, hidden: true } : s)) });
  return { ok: true };
}

/** The server's own version facts (`GET <origin>/api/version/`), each checked:
 *  `{ version, min_app_version, api_contract, shell_contract, runner_contract }` (a field it did
 *  not send, or sent malformed, is null), or `{ offline: true }` when it cannot be reached. */
const known = new Map(); // origin -> what it answered, for this launch (the chip mounts per page)
const VERSION_TEXT = /^[\w.+-]{1,40}$/;
const text = (v) => (typeof v === 'string' && VERSION_TEXT.test(v) ? v : null);
const contract = (v) => (Number.isSafeInteger(v) && v >= 0 ? v : null);

/** `fresh`: ask again, past what this launch remembered (the version block's "Check again"). */
async function version(origin, fetchFn = fetch, { fresh = false } = {}) {
  if (!origin) return { offline: true };
  if (fresh) known.delete(origin);
  if (known.has(origin)) return known.get(origin);
  let res;
  try {
    res = await fetchFn(`${origin}/api/version/`, { redirect: 'error', headers: { Accept: 'application/json' }, signal: AbortSignal.timeout(VERSION_TIMEOUT_MS) });
  } catch {
    return { offline: true };
  }
  if (res.status >= 500) return { offline: true };
  let body = null;
  try { body = res.ok ? await cappedJson(res) : null; } catch { /* not JSON, too big, or cut off */ }
  const b = body && typeof body === 'object' ? body : {};
  const facts = {
    version: text(b.version),
    min_app_version: text(b.min_app_version),
    api_contract: contract(b.api_contract),
    shell_contract: contract(b.shell_contract),
    runner_contract: contract(b.runner_contract),
  };
  if (facts.version) known.set(origin, facts);
  return facts;
}

/** The body as JSON, read to at most VERSION_MAX_BYTES: a server that says it sends more, or
 *  keeps sending, is cut off (null) — never buffered whole. */
async function cappedJson(res) {
  if (Number(res.headers.get('content-length')) > VERSION_MAX_BYTES || !res.body) return null;
  const reader = res.body.getReader();
  const parts = [];
  let size = 0;
  for (;;) {
    const { done, value } = await reader.read();
    if (done) break;
    size += value.byteLength;
    if (size > VERSION_MAX_BYTES) {
      reader.cancel().catch(() => {});
      return null;
    }
    parts.push(value);
  }
  return JSON.parse(Buffer.concat(parts).toString('utf8'));
}

/** The arguments a relaunch starts with: this run's, minus any Varic link — `varic:` or a lane's
 *  `varic-<lane>:` (Windows and Linux hand a link over in argv) — so a link meant for the old
 *  server never fires on the new one. */
function relaunchArgs(argv) {
  return argv.slice(1).filter((a) => !/^varic(-[a-z0-9]+)*:/i.test(String(a)));
}

/**
 * Switch to a server this computer has used before (the list above): a NATIVE confirm, Cancel
 * the default, then write the choice and relaunch. Native so no page — the server's included —
 * can draw it or click it. A new server goes through the chooser or a `connect` link instead.
 * `deps`: { baseDir, server, dialog, win, relaunch, resume? } (`resume`: see `remember`).
 */
async function switchTo(raw, { baseDir, server, dialog, win, relaunch, resume }) {
  if (server.locked) return { ok: false, error: 'Your organisation manages which server this app uses.' };
  const origin = validOrigin(raw, { local: server.local });
  if (!origin || !list(baseDir, server).some((s) => s.origin === origin)) return { ok: false, error: 'That is not a server this app has used.' };
  if (origin === server.origin) return { ok: true, current: true };
  const opts = {
    type: 'question',
    buttons: ['Cancel', 'Switch'],
    defaultId: 0,
    cancelId: 0,
    message: `Switch to ${nameOf(origin)}?`,
    detail: `${origin}\n\nYou've used this server before. Your projects there are kept.\n${server.origin ? `Your ${nameOf(server.origin)} data stays on this computer.\n` : ''}\nVaric restarts to switch.`,
  };
  if (!(await confirmed(dialog, win, opts))) return { ok: false, canceled: true };
  remember(baseDir, origin, 'switch', new Date(), resume);
  relaunch();
  return { ok: true };
}

const confirmed = async (dialog, win, opts) => (await (win ? dialog.showMessageBox(win, opts) : dialog.showMessageBox(opts))).response === 1;

const LOCKED = "Your organisation manages this app's server.";
const BUSY = 'Answer the open dialog first.';
const NOT_VARIC = "That address isn't a Varic server.";
const NOT_A_SERVER = 'That is not a Varic server address. Varic connects only to https servers.';

/**
 * Connect to `raw`, a server address from a `varic://connect` link or the chooser: the one way
 * to a server this computer has not used. Refused under MDM and for anything `validOrigin` is
 * not; the current server is nothing to do; one used before is `switchTo`. A new one must
 * answer `GET /api/version/` with its version (a Varic server, and up) AND pass the NATIVE
 * confirm, Cancel the default, which says what connecting means. Nothing is saved unless both.
 *
 * The order is the caller's. `askFirst` (a link, which any web page can fire): the confirm
 * comes first and the server is not contacted until the person said Connect. Otherwise (the
 * chooser, an address the person typed) the check comes first, so a typo is said inline.
 * `wanted()` false (the chooser was closed meanwhile) ends it before any dialog.
 * `deps`: switchTo's, plus `via` (what server.json records), `fetchFn`, `askFirst`, `wanted`.
 * Answers `{ ok }`, `{ ok, current }`, `{ ok: false, canceled }` or `{ ok: false, error }`.
 */
async function connectTo(raw, deps) {
  const { baseDir, server, dialog, win, relaunch, via = 'connect', fetchFn, askFirst = false, wanted = () => true, resume } = deps;
  const origin = validOrigin(raw, { local: server.local });
  if (origin && origin === server.origin) return { ok: true, current: true };
  if (server.locked) return { ok: false, error: LOCKED };
  if (!origin) return { ok: false, error: NOT_A_SERVER };
  if (list(baseDir, server).some((s) => s.origin === origin)) return switchTo(origin, deps);
  // Null when it is a Varic server, up; else why not: no answer, or an answer that is not Varic's.
  const notReady = async () => {
    const facts = await version(origin, fetchFn);
    if (facts.version) return null;
    return { ok: false, error: facts.offline ? `Couldn't reach a Varic server at ${hostOf(origin)}.` : NOT_VARIC };
  };
  const early = askFirst ? null : await notReady();
  if (early) return early;
  if (!wanted()) return { ok: false, canceled: true };
  const opts = {
    type: 'question',
    buttons: ['Cancel', 'Connect'],
    defaultId: 0,
    cancelId: 0,
    message: 'Connect Varic to this server?',
    detail: `${origin}\n\nVaric will talk only to this server.\nYou'll type your password on it.\nIt can run AI agents on this computer.\n\nVaric restarts to connect.`,
  };
  if (!(await confirmed(dialog, win, opts))) return { ok: false, canceled: true };
  const late = askFirst ? await notReady() : null;
  if (late) return late;
  remember(baseDir, origin, via, new Date(), resume);
  relaunch();
  return { ok: true };
}

/** One server dialog at a time, whoever asked: `run(work)` while one is open answers
 *  `{ ok: false, busy, error }` at once — never the open one's answer, which is its caller's —
 *  so no number of clicks shows two dialogs or relaunches twice. `run.busy()` says so. */
function serial() {
  let pending = null;
  const run = (work) => {
    if (pending) return Promise.resolve({ ok: false, busy: true, error: BUSY });
    pending = work().finally(() => { pending = null; });
    return pending;
  };
  run.busy = () => !!pending;
  return run;
}

/** `switchTo`, one at a time (`serial`). `deps()` is read when a switch starts. */
function switcher(deps, run = serial()) {
  return (raw) => run(() => switchTo(raw, deps()));
}

module.exports = {
  FILE, LOCKED, BUSY, NOT_VARIC, VERSION_MAX_BYTES, validOrigin, canonical, readStore, remember, workspaceName, takeResume, hasResume, recordUsed, resolve, needsServer, shellFeed, describe, list, forget, nameOf, version, relaunchArgs,
  switchTo, connectTo, serial, switcher,
};
