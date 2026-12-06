// The team pass's test harness (lib/teampass.js): a hosted server that mints, a local backend
// that takes the push, and timers fired by hand. Shared by teampass.test.js and
// teampass_heal.test.js.
const assert = require('node:assert/strict');
const fs = require('fs');
const os = require('os');
const path = require('path');

const cloudgate = require('../lib/cloudgate');
const teampass = require('../lib/teampass');

const LOCAL = 'http://127.0.0.1:5000';
const TOKEN = 'vmp_SECRETSECRET';
const ACME = { id: 7, name: 'Acme' };
const BETA = { id: 8, name: 'Other' };
const signedIn = (active, others = []) => ({ signedIn: true, data: { active, others } });
const pass = (ws = ACME, hoursLeft = 12) => ({
  token: TOKEN, prefix: 'vmp_SECR', vendors: ['openai'], base_urls: { openai: 'https://uat.varic.ai/llm/openai' },
  expires_at: new Date(Date.now() + hoursLeft * 3600e3).toISOString(), spend_cap_usd: 25, workspace: ws,
});
const res = (status, body) => ({ status, ok: status >= 200 && status < 300, json: async () => body });

function harness(over = {}) {
  const appDir = fs.mkdtempSync(path.join(os.tmpdir(), 'teampass-test-'));
  const h = {
    appDir, admitted: true, ws: signedIn(ACME), mint: (ws) => res(201, pass(ws)),
    keys: { signedIn: true, data: { keys: [{ provider: 'openai', label: 'OpenAI' }] } },
    server: { signedIn: true, data: { connected: false } },
    pushes: [], hosted: [], logs: [], timers: [], pushAnswer: () => res(200, {}), switched: 0, keysRead: [],
  };
  h.tp = teampass.create({
    appDir,
    baseUrl: () => LOCAL,
    hostToken: () => 'HOST',
    admitted: () => h.admitted,
    read: async (kind, id, wsId) => {
      assert.ok(['workspaces', 'aiKeys', 'endpoint'].includes(kind), kind);
      if (kind === 'workspaces') return h.ws;
      if (kind === 'endpoint') return h.server;
      // The workspace `run` just read from the server's own list: never asked for again.
      assert.equal(typeof wsId, 'object', 'a pass read names a vetted workspace');
      h.keysRead.push(wsId.id);
      return h.keys;
    },
    send: async (method, pathname) => {
      h.hosted.push(`${method} ${pathname}`);
      const id = Number(pathname.split('/')[4]);
      return method === 'POST' ? h.mint({ id, name: id === 7 ? 'Acme' : 'Other' }) : res(204, null);
    },
    fetch: async (url, opts) => {
      const answer = h.pushAnswer();
      if (answer instanceof Error) throw answer;
      h.pushes.push({ url, headers: opts.headers, body: JSON.parse(opts.body), method: opts.method });
      return answer;
    },
    log: (line) => h.logs.push(line),
    switched: () => { h.switched += 1; },
    setTimeout: (fn, ms) => { const t = { fn, ms }; h.timers.push(t); return t; },
    clearTimeout: (t) => { h.timers = h.timers.filter((x) => x !== t); },
    ...over,
  });
  h.fire = async () => { h.timers.sort((a, b) => a.ms - b.ms); const due = h.timers.shift(); await due.fn(); };
  return h;
}

module.exports = { LOCAL, TOKEN, ACME, BETA, signedIn, pass, res, harness };
