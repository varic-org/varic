// The install secret. Every key the local backend uses derives from it — including the one
// that encrypts stored credentials — so a secret that is regenerated over an existing
// database silently destroys them, and one written in plaintext gives them away.
const { test } = require('node:test');
const assert = require('node:assert');
const fs = require('fs');
const os = require('os');
const path = require('path');

const { loadInstallSecret, secretPath, FILE } = require('../lib/backend/install-secret');

function fakeSafeStorage({ available = true, key = 'K1' } = {}) {
  return {
    isEncryptionAvailable: () => available,
    encryptString: (s) => Buffer.from(`ENC:${key}:${s}`, 'utf8'),
    decryptString: (buf) => {
      const s = buf.toString('utf8');
      if (!s.startsWith(`ENC:${key}:`)) throw new Error('bad blob');
      return s.slice(`ENC:${key}:`.length);
    },
  };
}

function install() {
  const appDir = fs.mkdtempSync(path.join(os.tmpdir(), 'varic-install-secret-'));
  const dataDir = path.join(appDir, 'backend');
  fs.mkdirSync(dataDir);
  return { appDir, dbPath: path.join(dataDir, 'varic.sqlite3') };
}

test('a fresh install gets 32 random bytes as hex, sealed in backend-install.enc', () => {
  const at = install();
  const value = loadInstallSecret({ ...at, safeStorage: fakeSafeStorage() });
  assert.match(value, /^[0-9a-f]{64}$/);
  assert.equal(path.basename(secretPath(at.appDir)), FILE);
  assert.equal(FILE, 'backend-install.enc');
  assert.ok(fs.existsSync(secretPath(at.appDir)));
});

test('the file is 0600 and the secret is not readable in it', () => {
  const at = install();
  const value = loadInstallSecret({ ...at, safeStorage: fakeSafeStorage() });
  const file = secretPath(at.appDir);
  assert.equal(fs.statSync(file).mode & 0o777, 0o600);
  assert.ok(!fs.readFileSync(file, 'utf8').includes(value));
  // Nothing else was left beside it (the temp file it was written through).
  assert.deepEqual(fs.readdirSync(at.appDir).sort(), ['backend', FILE].sort());
});

test('the same secret comes back on every later start', () => {
  const at = install();
  const ss = fakeSafeStorage();
  const first = loadInstallSecret({ ...at, safeStorage: ss });
  fs.writeFileSync(at.dbPath, 'db');
  assert.equal(loadInstallSecret({ ...at, safeStorage: ss }), first);
  assert.equal(loadInstallSecret({ ...at, safeStorage: ss }), first);
});

test('a database with NO secret file is a refusal, and nothing is generated', () => {
  const at = install();
  fs.writeFileSync(at.dbPath, 'db');
  assert.throws(() => loadInstallSecret({ ...at, safeStorage: fakeSafeStorage() }), /is missing, and the data in .* cannot be opened/);
  assert.ok(!fs.existsSync(secretPath(at.appDir)), 'a new secret must not be written over an existing database');
});

test('a database whose secret cannot be decrypted is a refusal, and the file is left as it was', () => {
  const at = install();
  loadInstallSecret({ ...at, safeStorage: fakeSafeStorage({ key: 'K1' }) });
  fs.writeFileSync(at.dbPath, 'db');
  const before = fs.readFileSync(secretPath(at.appDir), 'utf8');
  // Another keychain identity: the dev build reading what the signed build sealed.
  assert.throws(() => loadInstallSecret({ ...at, safeStorage: fakeSafeStorage({ key: 'K2' }) }), /could not be read from the keychain/);
  assert.equal(fs.readFileSync(secretPath(at.appDir), 'utf8'), before);
});

test('a database whose secret file is garbage or the wrong shape is a refusal', () => {
  const ss = fakeSafeStorage();
  for (const content of ['', 'not base64 at all !!', ss.encryptString('too-short').toString('base64')]) {
    const at = install();
    fs.writeFileSync(at.dbPath, 'db');
    fs.writeFileSync(secretPath(at.appDir), content);
    assert.throws(() => loadInstallSecret({ ...at, safeStorage: ss }), /could not be read from the keychain/);
    assert.equal(fs.readFileSync(secretPath(at.appDir), 'utf8'), content);
  }
});

test('no OS encryption is a refusal whether or not a database exists — never plaintext', () => {
  for (const withDb of [false, true]) {
    for (const safeStorage of [fakeSafeStorage({ available: false }), null, {}]) {
      const at = install();
      if (withDb) fs.writeFileSync(at.dbPath, 'db');
      assert.throws(() => loadInstallSecret({ ...at, safeStorage }), /keychain is unavailable/);
      assert.ok(!fs.existsSync(secretPath(at.appDir)));
    }
  }
});

// Linux with no secret service: Electron says encryption is available and uses a password
// compiled into Chromium.
test('Linux with no keyring is a refusal that names what to install — never the built-in password', () => {
  const at = install();
  const safeStorage = { ...fakeSafeStorage(), getSelectedStorageBackend: () => 'basic_text' };
  assert.throws(() => loadInstallSecret({ ...at, safeStorage, platform: 'linux' }), /keychain is unavailable.*GNOME Keyring or KWallet/);
  assert.ok(!fs.existsSync(secretPath(at.appDir)));
  const real = { ...fakeSafeStorage(), getSelectedStorageBackend: () => 'gnome_libsecret' };
  assert.match(loadInstallSecret({ ...at, safeStorage: real, platform: 'linux' }), /^[0-9a-f]{64}$/);
});

test('an unreadable secret with NO database is replaced: nothing was ever written under it', () => {
  const at = install();
  const old = loadInstallSecret({ ...at, safeStorage: fakeSafeStorage({ key: 'K1' }) });
  const fresh = loadInstallSecret({ ...at, safeStorage: fakeSafeStorage({ key: 'K2' }) });
  assert.match(fresh, /^[0-9a-f]{64}$/);
  assert.notEqual(fresh, old);
  assert.equal(fs.statSync(secretPath(at.appDir)).mode & 0o777, 0o600);
});

test('a secret that cannot be saved is a refusal, not a secret that lives only in memory', () => {
  const at = install();
  fs.rmSync(at.appDir, { recursive: true });
  fs.writeFileSync(at.appDir, 'a file where the folder should be');
  assert.throws(() => loadInstallSecret({ ...at, safeStorage: fakeSafeStorage() }), /Varic cannot start/);
});

test('every refusal is one sentence that starts the same way', () => {
  const at = install();
  fs.writeFileSync(at.dbPath, 'db');
  try {
    loadInstallSecret({ ...at, safeStorage: fakeSafeStorage() });
    assert.fail('expected a refusal');
  } catch (e) {
    assert.match(e.message, /^Varic cannot start: /);
    assert.ok(!e.message.includes('\n'));
  }
});

// Two first starts at the same instant used to each generate a secret; the last rename won
// and the other process ran a server whose stored credentials nothing could decrypt later.
test('two first starts at the same instant end with ONE secret, the one on disk', async () => {
  const { spawn } = require('child_process');
  const racer = `
    const { loadInstallSecret } = require(${JSON.stringify(require.resolve('../lib/backend/install-secret'))});
    const [appDir, at] = process.argv.slice(1);
    const safeStorage = { isEncryptionAvailable: () => true, encryptString: (s) => Buffer.from('ENC:K1:' + s), decryptString: (b) => b.toString().slice(7) };
    while (Date.now() < Number(at)) { /* both leave at the same instant */ }
    process.stdout.write(loadInstallSecret({ appDir, dbPath: appDir + '/backend/varic.sqlite3', safeStorage }));
  `;
  for (let round = 0; round < 6; round++) {
    const at = install();
    const start = String(Date.now() + 200);
    const held = await Promise.all([0, 1].map(() => new Promise((resolve) => {
      let out = '';
      const proc = spawn(process.execPath, ['-e', racer, at.appDir, start]);
      proc.stdout.on('data', (d) => { out += d; });
      proc.on('close', () => resolve(out));
    })));
    const onDisk = loadInstallSecret({ ...at, safeStorage: fakeSafeStorage() });
    assert.match(onDisk, /^[0-9a-f]{64}$/);
    assert.deepEqual(held, [onDisk, onDisk]);
    assert.deepEqual(fs.readdirSync(at.appDir).sort(), ['backend', FILE].sort());
  }
});

test('the file and its folder are on the disk before the secret is handed out', () => {
  const at = install();
  const synced = [];
  const real = fs.fsyncSync;
  fs.fsyncSync = (fd) => { synced.push(fs.fstatSync(fd).isDirectory() ? 'dir' : 'file'); return real(fd); };
  try {
    loadInstallSecret({ ...at, safeStorage: fakeSafeStorage() });
  } finally {
    fs.fsyncSync = real;
  }
  assert.deepEqual(synced, ['file', 'dir']);
});

test('a temp file a crashed start left behind does not refuse the next start', () => {
  const at = install();
  fs.writeFileSync(`${secretPath(at.appDir)}.${process.pid}.tmp`, 'left by a crash');
  assert.match(loadInstallSecret({ ...at, safeStorage: fakeSafeStorage() }), /^[0-9a-f]{64}$/);
});

test('a keychain that throws while sealing is the plain sentence, not its own error text', () => {
  const at = install();
  const safeStorage = { ...fakeSafeStorage(), encryptString: () => { throw new Error('seal failed: keychain detail'); } };
  assert.throws(() => loadInstallSecret({ ...at, safeStorage }), (e) => /^Varic cannot start: .*keychain could not protect/.test(e.message) && !/seal failed/.test(e.message));
  assert.ok(!fs.existsSync(secretPath(at.appDir)));
});

test('an unreadable secret is replaced without touching what a link at that name points to', () => {
  const at = install();
  const elsewhere = path.join(at.appDir, 'backend', 'keep.txt');
  fs.writeFileSync(elsewhere, 'keep me');
  fs.symlinkSync(elsewhere, secretPath(at.appDir));
  assert.match(loadInstallSecret({ ...at, safeStorage: fakeSafeStorage() }), /^[0-9a-f]{64}$/);
  assert.equal(fs.readFileSync(elsewhere, 'utf8'), 'keep me');
  assert.ok(fs.lstatSync(secretPath(at.appDir)).isFile());
});
