// THE VERSION BLOCK: whether this app may work with its server, and the page that says why not.
//
// Only major.minor counts, on both sides. services/backend/core/release.py promises that a patch
// never breaks an app of its own minor, and states the floor as `min_app_version`
// (`<major>.<minor>.0`). An app below the floor is too old; an app whose minor is past the
// server's is too new. Anything unknown — offline, a field missing or malformed — is no block:
// a broken version endpoint must never lock anyone out.
//
// The page is a shell `data:` page with no bridge, like lib/serverchoose.js's chooser: it asks
// by navigating to ASK (`download`, `recheck`, `open`) and is answered with executeJavaScript.
// Where it sits over the window is lib/serverchoose.js's. Electron-free.
const { accent, colours, escapeHtml } = require('./backend/page');
const { stillMark } = require('./backend/mark');
const { LOCKED } = require('./server');

// release.py's _SEMVER: the same shapes, and no leading `v`.
const SEMVER = /^(\d+)\.(\d+)(?:\.(\d+))?(?:-([0-9A-Za-z.-]+))?(?:\+[0-9A-Za-z.-]+)?$/;
const CSP = "<meta http-equiv=\"Content-Security-Policy\" content=\"default-src 'none'; style-src 'unsafe-inline'; script-src 'unsafe-inline'\">";

function core(text) {
  const m = typeof text === 'string' ? SEMVER.exec(text) : null;
  return m ? [Number(m[1]), Number(m[2])] : null;
}

const cmp = (a, b) => a[0] - b[0] || a[1] - b[1];

/** A server whose floor is above its own version: its facts cannot both be true. */
function inconsistent(facts) {
  const srv = core(facts && facts.version);
  const min = core(facts && facts.min_app_version);
  return !!srv && !!min && cmp(min, srv) > 0;
}

/** 'ok', 'older' (the app is below the server's floor) or 'newer' (past the server). A
 *  pre-release app (an rc tried against a released server) is never too new. */
function verdict(appVersion, facts) {
  if (!facts || facts.offline || inconsistent(facts)) return 'ok';
  const app = core(appVersion);
  const srv = core(facts.version);
  const min = core(facts.min_app_version);
  if (!app || !srv || !min) return 'ok';
  if (cmp(app, min) < 0) return 'older';
  if (cmp(app, srv) > 0 && !SEMVER.exec(appVersion)[4]) return 'newer';
  return 'ok';
}

function copy({ kind, name, host, appVersion, serverVersion, minAppVersion, canDownload }) {
  if (kind === 'older') {
    return {
      title: 'Update Varic to use this server',
      body: `${name} needs Varic ${minAppVersion} or later. This app is ${appVersion}. `
        + (canDownload ? 'Download the new version, install it, then open Varic again.' : `Ask whoever runs ${host} where to get it.`),
      primary: canDownload ? ['download', 'Download Varic'] : ['recheck', 'Check again'],
    };
  }
  if (canDownload) {
    return {
      title: 'This app is newer than your server',
      body: `This app is Varic ${appVersion}. ${host} is on ${serverVersion}. Download the app for that version, or ask whoever runs ${host} to update it.`,
      primary: ['download', `Download Varic ${core(serverVersion).join('.')}`],
      secondary: ['recheck', 'Check again'],
    };
  }
  return {
    title: 'Your server needs an update',
    body: `This app is Varic ${appVersion}. ${name} is on ${serverVersion}, which is older. Ask whoever runs ${host} to update it, or use another server.`,
    primary: ['recheck', 'Check again'],
  };
}

/** Where "Download Varic" goes: the build's own release feed's "Other versions" page, at the
 *  server's version and this platform (distribution/versions.html picks the newest app of that
 *  major.minor). Varic's feed, not the server's: a company server need not host any app.
 *  Null where the feed is not https — the block then says to ask whoever runs the server. */
function downloadUrl(releasesBase, serverVersion, platform) {
  if (!/^https:\/\//i.test(releasesBase || '') || !core(serverVersion)) return null;
  const q = new URLSearchParams({ v: serverVersion, ...(platform ? { platform } : {}) });
  return `${releasesBase.replace(/\/+$/, '')}/versions.html?${q}`;
}

/** The block's page. `kind` is verdict()'s 'older' or 'newer'; `ask` is where it asks (ASK). */
function blockUrl(o) {
  const c = colours(o.dark, o.palette);
  const a = accent(o.dark, o.palette);
  const t = copy(o);
  const esc = escapeHtml;
  const btn = (id, label, primary) => `<button type="button" id="${id}"${primary ? ' class="go" autofocus' : ''} onclick="ask('${id}')">${esc(label)}</button>`;
  const row = btn(t.primary[0], t.primary[1], true) + (t.secondary ? btn(t.secondary[0], t.secondary[1], false) : '')
    + (o.locked ? '' : btn('open', 'Change server…', false)) + btn('personal', 'Use this computer', false);
  const html = `<!doctype html><html lang="en"><meta charset="utf-8">${CSP}<title>Varic</title><style>
html,body{margin:0;height:100%}
body{display:flex;flex-direction:column;align-items:center;justify-content:center;font:15px/1.5 -apple-system,system-ui,sans-serif;background:${c.bg};color:${c.fg};-webkit-app-region:drag}
main{display:flex;flex-direction:column;align-items:center;gap:18px;padding:0 32px;text-align:center}
h1{font-size:20px;line-height:1.3;font-weight:600;margin:0;max-width:30em}
p{margin:0;max-width:34em}
.row{display:flex;gap:8px;justify-content:center}
button{-webkit-app-region:no-drag;font:inherit;font-size:14px;padding:6px 18px;border:0;border-radius:6px;background:${c.fill};color:${c.fg}}
button.go{background:${a.bg};color:${a.fg}}button:disabled{opacity:.6}
button:focus-visible{outline:2px solid ${a.bg};outline-offset:2px}
#still{min-height:1.5em;color:${c.muted};font-size:13px}
footer{font:12px ui-monospace,SFMono-Regular,Menlo,monospace;color:${c.muted}}
</style><body><main>${stillMark()}
<h1>${esc(t.title)}</h1>
<p>${esc(t.body)}${o.locked ? ` ${esc(LOCKED)}` : ''}</p>
<div class="row">${row}</div>
<p id="still" role="status"></p>
<footer>App ${esc(o.appVersion)} · Server ${esc(o.serverVersion)} · ${esc(o.origin)}</footer></main>
<script>
const ask = (what) => {
  if (what === 'recheck') { const b = document.getElementById('recheck'); if (b.disabled) return; b.disabled = true; b.textContent = 'Checking…'; }
  location.href = ${JSON.stringify(o.ask)} + '?' + what + '=1';
};
window.still = (text) => { const b = document.getElementById('recheck'); if (b) { b.disabled = false; b.textContent = 'Check again'; b.focus(); } document.getElementById('still').textContent = text; };
</script>`;
  return `data:text/html;charset=utf-8,${encodeURIComponent(html)}`;
}

module.exports = { core, verdict, inconsistent, downloadUrl, blockUrl };
