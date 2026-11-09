// Stand-ins for the Electron surface lib/cloudview.js is handed, shared by its three suites
// (cloudview.test.js, cloudview_lock.test.js, cloudgate.test.js). Nothing here is Electron.
const fs = require('fs');
const os = require('os');
const path = require('path');

const { install, CHANGED } = require('../lib/cloudview');

const HOSTED = 'https://uat.varic.ai';
const LOCAL = 'http://127.0.0.1:5000';
const PAGE = '/devtools?project_id=3';

function fakeContents(startUrl = '') {
  const wc = {
    handlers: {}, onces: {}, ran: [], loaded: [], focused: 0, closed: 0, cleared: 0, url: startUrl,
    on: (event, fn) => { wc.handlers[event] = fn; },
    once: (event, fn) => { wc.onces[event] = fn; },
    // What the page answers a script with: nothing, unless a test says (`wc.answer`).
    executeJavaScript: (code) => { wc.ran.push(code); return Promise.resolve(wc.answer ? wc.answer(code) : undefined); },
    setWindowOpenHandler: (fn) => { wc.openHandler = fn; },
    loadURL: (url) => { wc.loaded.push(url); wc.url = url; return Promise.resolve(); },
    getURL: () => wc.url,
    focus: () => { wc.focused += 1; },
    close: () => { wc.closed += 1; },
    navigationHistory: { clear: () => { wc.cleared += 1; } },
  };
  // The main frame is wherever the webContents is: an IPC event from it carries this frame.
  wc.mainFrame = { get url() { return wc.url; } };
  return wc;
}

function fakeWin(url = `${LOCAL}/devtools/projects`) {
  const win = {
    handlers: {}, children: [], destroyed: false, webContents: fakeContents(url),
    contentView: {
      addChildView: (v) => { win.children.push(v); },
      removeChildView: (v) => { win.children = win.children.filter((x) => x !== v); },
    },
    on: (event, fn) => { win.handlers[event] = fn; },
    once: (event, fn) => { win.handlers[event] = fn; },
    removeListener: (event) => { delete win.handlers[event]; },
    getContentSize: () => [1200, 772],
    isDestroyed: () => win.destroyed,
  };
  return win;
}

const json = (status, body) => ({ status, ok: status >= 200 && status < 300, json: async () => body });

/**
 * One app: a window, the hosted partition (`jar`), the four channels, and what main.js is
 * asked for (`local`: every `showLocal()`; `sentences`: every `showSentence(text)`).
 *
 * `jar.answer(url, opts)` is the hosted server. By default it says yes to everything, and the
 * rig is returned ALREADY SIGNED IN with its records emptied — a suite about the view starts
 * where the app does once the gate is behind it. `admitted: false` returns it before
 * `enter()`, for the suite about the gate.
 */
async function rig({ admitted = true, hooks = {}, ...over } = {}) {
  const views = [];
  const opened = [];
  const sent = [];
  const fetched = [];
  const local = [];
  const sentences = [];
  // ONE session for the partition, as in Electron: it outlives every view built on it.
  const jar = {
    secured: 0, partitions: [], cleared: 0, cookies: [{ name: 'csrftoken', value: 'CSRF' }],
    answer: async () => json(200, []),
  };
  const partition = {
    fetch: (url, opts) => { fetched.push([url, opts]); return jar.answer(url, opts); },
    cookies: { get: async ({ name }) => jar.cookies.filter((c) => c.name === name) },
    clearStorageData: async () => { jar.cleared += 1; jar.cookies = []; },
  };
  class FakeView {
    constructor(options) {
      this.options = options;
      this.session = {};
      this.bounds = null;
      this.visible = true;
      this.background = null;
      this.seen = []; // every setVisible, in order
      this.webContents = fakeContents();
      this.webContents.session = {
        setPermissionRequestHandler: (fn) => { jar.secured += 1; this.session.request = fn; },
        setPermissionCheckHandler: (fn) => { this.session.check = fn; },
      };
      views.push(this);
    }

    setBounds(b) { this.bounds = b; }

    setVisible(v) { this.visible = v; this.seen.push(v); }

    setBackgroundColor(c) { this.background = c; }
  }
  const channels = {};
  const ipcMain = { handle: (channel, fn) => { channels[channel] = fn; } };
  const ctx = {
    apiUrl: HOSTED,
    runtime: { baseUrl: LOCAL },
    appDir: fs.mkdtempSync(path.join(os.tmpdir(), 'cloudview-test-')),
    WebContentsView: FakeView,
    session: { fromPartition: (name) => { jar.partitions.push(name); return partition; } },
    shell: { openExternal: async (url) => { opened.push(url); } },
    send: (channel, payload) => { sent.push([channel, payload]); },
    log: () => {},
    win: fakeWin(),
    ...over,
  };
  const cloud = install(ctx, ipcMain, {
    showLocal: () => { local.push(ctx.win && ctx.win.webContents ? ctx.win.webContents.getURL() : null); },
    showSentence: (text) => { sentences.push(text); },
    ...hooks,
  });
  if (admitted) {
    await cloud.enter();
    for (const list of [sent, fetched, local, jar.partitions]) list.length = 0;
  }
  // The channels as the main window's own page calls them: its webContents, its main frame.
  const page = ctx.win && ctx.win.webContents ? asPage(ctx.win.webContents) : {};
  return { ctx, ipcMain, channels, views, opened, sent, fetched, local, sentences, jar, cloud, page };
}

/** An IPC event from `wc`'s main frame, as Electron hands one to a handler. */
const asPage = (wc) => ({ sender: wc, senderFrame: wc.mainFrame });
const event = () => ({ prevented: false, preventDefault() { this.prevented = true; } });
const changes = (sent) => sent.filter(([channel]) => channel === CHANGED).length;
const tick = () => new Promise((resolve) => setImmediate(resolve));

// What the user sees over the window's own page: a view on it that is not hidden. A kept view
// stays on the window once put there (lib/cloudview.js), hidden while taken away.
const inSight = (win) => win.children.filter((v) => v.visible);

module.exports = { HOSTED, LOCAL, PAGE, fakeContents, fakeWin, json, rig, asPage, event, changes, tick, inSight };
