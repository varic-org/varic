// A Linux AppImage registers itself with the desktop: without an entry of its own, the
// varic:// link the browser is sent to after sign-in opens nothing.
const { test } = require('node:test');
const assert = require('node:assert');
const fs = require('fs');
const os = require('os');
const path = require('path');

const { register, entry, quoteExec, ENTRY, SCHEME_TYPE } = require('../lib/linuxdesktop');

function home() {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'varic-linuxdesktop-'));
  const iconFrom = path.join(dir, 'icon.png');
  fs.writeFileSync(iconFrom, 'png');
  return { dir, iconFrom, file: path.join(dir, '.local', 'share', 'applications', ENTRY) };
}

const base = (h, over = {}) => ({
  packaged: true, platform: 'linux', homedir: h.dir, iconFrom: h.iconFrom,
  env: { APPIMAGE: '/home/u/Apps/varic-1.0.0-x86_64.AppImage' }, run: () => {}, ...over,
});

test('a running AppImage writes an entry that starts it with the link, and takes varic://', () => {
  const h = home();
  const ran = [];
  assert.equal(register(base(h, { run: (cmd, args) => ran.push([cmd, ...args]) })), true);
  const body = fs.readFileSync(h.file, 'utf8');
  assert.match(body, /^Exec="\/home\/u\/Apps\/varic-1\.0\.0-x86_64\.AppImage" %U$/m);
  assert.match(body, /^MimeType=x-scheme-handler\/varic;$/m);
  assert.deepEqual(ran, [['xdg-mime', 'default', ENTRY, SCHEME_TYPE]]);
  assert.ok(fs.existsSync(path.join(h.dir, '.local', 'share', 'icons', 'hicolor', '256x256', 'apps', 'varic.png')));
});

test('the entry follows the file when the AppImage has moved', () => {
  const h = home();
  register(base(h));
  register(base(h, { env: { APPIMAGE: '/opt/varic.AppImage' } }));
  assert.match(fs.readFileSync(h.file, 'utf8'), /^Exec="\/opt\/varic\.AppImage" %U$/m);
});

test('XDG_DATA_HOME is where the entry goes when the user has set one', () => {
  const h = home();
  const data = path.join(h.dir, 'data');
  register(base(h, { env: { APPIMAGE: '/opt/varic.AppImage', XDG_DATA_HOME: data } }));
  assert.ok(fs.existsSync(path.join(data, 'applications', ENTRY)));
  assert.ok(!fs.existsSync(h.file));
});

test('nothing is written off Linux, from source, or for an installed package', () => {
  for (const over of [{ platform: 'darwin' }, { platform: 'win32' }, { packaged: false }, { env: {} }]) {
    const h = home();
    assert.equal(register(base(h, over)), false);
    assert.ok(!fs.existsSync(h.file));
  }
});

test('a home that cannot be written to costs the link, never the start', () => {
  const h = home();
  const fsImpl = { ...fs, mkdirSync: () => { throw new Error('EROFS'); } };
  assert.equal(register(base(h, { fsImpl })), false);
});

test('a path with spaces and shell characters is one quoted Exec argument', () => {
  assert.equal(quoteExec('/home/u/My Apps/va"r$i`c\\100%.AppImage'), '"/home/u/My Apps/va\\"r\\$i\\`c\\\\100%%.AppImage"');
  assert.match(entry('/a b/varic.AppImage'), /^Exec="\/a b\/varic\.AppImage" %U$/m);
});

// Varic UAT's AppImage is its own app: its own entry file, scheme, name and icon.
test('a lane build writes its own entry and takes its own scheme', () => {
  const h = home();
  const ran = [];
  const identity = require('../lib/environments').identityFor('uat');
  assert.equal(register(base(h, { identity, run: (cmd, args) => ran.push([cmd, ...args]) })), true);
  const file = path.join(h.dir, '.local', 'share', 'applications', 'varic-uat.desktop');
  const body = fs.readFileSync(file, 'utf8');
  assert.match(body, /^Name=Varic UAT$/m);
  assert.match(body, /^MimeType=x-scheme-handler\/varic-uat;$/m);
  assert.match(body, /^Icon=varic-uat$/m);
  assert.ok(!fs.existsSync(h.file), 'Varic\'s own entry is left alone');
  assert.deepEqual(ran, [['xdg-mime', 'default', 'varic-uat.desktop', 'x-scheme-handler/varic-uat']]);
  assert.ok(fs.existsSync(path.join(h.dir, '.local', 'share', 'icons', 'hicolor', '256x256', 'apps', 'varic-uat.png')));
});
