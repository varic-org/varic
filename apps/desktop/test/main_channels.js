#!/usr/bin/env node
// Which IPC channels the REAL main.js registers. Loads main.js under a stand-in `electron`
// that never becomes ready: no window, no child. Prints { handle, on, webPreferences }.
//
//   node apps/desktop/test/main_channels.js
//
// A script, not a test: main.js installs signal handlers and is meant to be loaded once per
// process, so test/main_surface.test.js and scripts/smoke_backend.js each run this in a child.
const Module = require('module');
const path = require('path');

const channels = { handle: [], on: [] };
const paths = { userData: path.join(process.env.HOME || '/nonexistent', 'varic-desktop') };
const noop = () => {};
const app = {
  isPackaged: false,
  getVersion: () => '0.0.0',
  getPath: (key) => paths[key] || path.join(paths.userData, key),
  setPath: (key, value) => { paths[key] = value; },
  setAsDefaultProtocolClient: () => true,
  requestSingleInstanceLock: () => true,
  isReady: () => false,
  whenReady: () => new Promise(noop),
  on: noop,
  quit: noop,
  exit: (code) => process.exit(code),
};
const electron = {
  app,
  ipcMain: {
    handle: (channel) => channels.handle.push(channel),
    on: (channel) => channels.on.push(channel),
  },
  BrowserWindow: class {}, Menu: {}, Tray: class {}, Notification: class {},
  dialog: {}, nativeImage: {}, nativeTheme: { shouldUseDarkColors: false, on: noop }, safeStorage: {}, shell: {},
};

// The host context main.js builds, kept so the window options below are made from ITS values.
const hostctx = require('../lib/hostctx');
const makeHostContext = hostctx.makeHostContext;
let ctx = null;
hostctx.makeHostContext = (deps) => { ctx = makeHostContext(deps); return ctx; };

const load = Module._load;
Module._load = (request, parent, isMain) => (request === 'electron' ? electron : load(request, parent, isMain));
require('../main.js');
Module._load = load;

// What the window would be built with, from main.js's own context.
const webPreferences = Object.keys(require('../lib/window').windowOptions(ctx).webPreferences);
process.stdout.write(JSON.stringify({ ...channels, webPreferences }));
