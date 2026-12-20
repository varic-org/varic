// The cloud view's preload. That view shows a REMOTE site, so what this file puts in the
// page is the whole of what the app tells it: one inert boolean and one inert list. Not `window.varic`, no
// method, no API base, and no ipcRenderer — a marker cannot be called.
//
// Run: npm test --prefix apps/desktop
const { test } = require('node:test');
const assert = require('node:assert/strict');
const fs = require('fs');
const path = require('path');
const Module = require('module');

const FILE = path.join(__dirname, '..', 'lib', 'cloud-preload.js');

function loadCloudPreload() {
  const exposed = [];
  const touched = [];
  const electron = new Proxy({ contextBridge: { exposeInMainWorld: (name, value) => { exposed.push([name, value]); } } }, {
    get: (target, key) => { touched.push(key); return target[key]; },
  });
  const load = Module._load;
  Module._load = (request, parent, isMain) => (request === 'electron' ? electron : load(request, parent, isMain));
  try {
    delete require.cache[require.resolve(FILE)];
    require(FILE);
  } finally {
    Module._load = load;
  }
  return { exposed, touched };
}

test('the page is given exactly two inert keys: the marker and the pages handed back', () => {
  const { exposed } = loadCloudPreload();
  assert.deepEqual(exposed, [['varicCloudWindow', true], ['varicCloudHandsBack', ['personal', 'menu', 'github']]]);
});

test('it reaches for contextBridge and nothing else: no ipcRenderer, so no channel into main', () => {
  const { touched } = loadCloudPreload();
  assert.deepEqual(touched, ['contextBridge']);
  const src = fs.readFileSync(FILE, 'utf8').replace(/^\s*\/\/.*$/gm, '');
  assert.equal(/ipcRenderer|require\((?!'electron'\))/.test(src), false, 'a sandboxed preload that requires nothing but electron');
  assert.equal(/\bvaric\b(?!CloudWindow)/.test(src.replace(/varicCloudWindow/g, '')), false, 'never window.varic');
});
