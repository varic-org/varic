const { test } = require('node:test');
const assert = require('node:assert');
const fs = require('fs');
const os = require('os');
const path = require('path');
const crypto = require('crypto');
const { execFileSync } = require('child_process');
const { keyMatchesPin } = require('../lib/signing');

function keypair() {
  const { publicKey, privateKey } = crypto.generateKeyPairSync('ed25519');
  return {
    priv: privateKey.export({ type: 'pkcs8', format: 'pem' }),
    pub: publicKey.export({ type: 'spki', format: 'pem' }),
  };
}

test('keyMatchesPin accepts a private key that derives the pinned public key', () => {
  const k = keypair();
  assert.strictEqual(keyMatchesPin(k.priv, k.pub), true);
});

// The 0.2.12 failure: a retired key still on the release machine after a rotation.
// It signs happily, and every installed app then rejects the update in silence.
test('keyMatchesPin rejects a private key from a different keypair', () => {
  const retired = keypair();
  const current = keypair();
  assert.strictEqual(keyMatchesPin(retired.priv, current.pub), false);
});

test('keyMatchesPin ignores PEM whitespace differences', () => {
  const k = keypair();
  assert.strictEqual(keyMatchesPin(`\n${k.priv.trim()}\n\n`, `${k.pub.trim()}\r\n`), true);
});

test('keyMatchesPin never throws on malformed input', () => {
  const k = keypair();
  for (const [priv, pub] of [
    ['not a key', k.pub],
    [k.priv, 'not a key'],
    ['', ''],
    [undefined, undefined],
    [k.pub, k.pub], // a public key where a private one belongs
  ]) {
    assert.strictEqual(keyMatchesPin(priv, pub), false);
  }
});

// End-to-end on the real release tool: the guard must fire BEFORE anything is
// signed or built. Runs `shell` with a mismatched key and a .dmg path that does
// not exist — the key refusal has to win, proving the check comes first.
test('release-ui.mjs refuses to sign with a key that is not the pinned one', () => {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'signkey-'));
  const wrongKey = path.join(dir, 'retired.pem');
  fs.writeFileSync(wrongKey, keypair().priv, { mode: 0o600 });
  const script = path.join(__dirname, '..', '..', '..', 'infra', 'scripts', 'release-ui.mjs');

  let status = 0;
  let stderr = '';
  try {
    execFileSync('node', [script, 'shell', '0.0.0-test', 'macos-arm64=/definitely/no/such.dmg'], {
      env: { ...process.env, VARIC_RELEASE_KEY: wrongKey },
      encoding: 'utf8',
      stdio: ['ignore', 'pipe', 'pipe'],
    });
  } catch (e) {
    status = e.status;
    stderr = e.stderr || '';
  }

  assert.strictEqual(status, 1, 'expected a non-zero exit');
  assert.match(stderr, /REFUSING TO SIGN/);
  assert.match(stderr, /not the one shipped apps trust/);
  assert.doesNotMatch(stderr, /No macos-arm64 build at/, 'key check must run before the build check');
});
