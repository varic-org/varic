// The organisation's managed server (lib/server-mdm.js): read only from where an administrator
// writes it. On macOS that is the MANAGED plist, never the user's own defaults.
//
// Run: npm test --prefix apps/desktop
const { test } = require('node:test');
const assert = require('node:assert/strict');
const fs = require('fs');

const mdm = require('../lib/server-mdm');

const ACME = 'https://varic.acme.com';
const BUNDLE = 'ai.varic.desktop';

test('macOS: the per-user managed plist first, then the machine one, and nothing else', () => {
  const read = (files) => {
    const asked = [];
    const value = mdm.readManaged({ platform: 'darwin', bundleId: BUNDLE, user: 'ada', plist: (f) => { asked.push(f); return files[f] || null; } });
    return { value, asked };
  };
  const user = `/Library/Managed Preferences/ada/${BUNDLE}.plist`;
  const machine = `/Library/Managed Preferences/${BUNDLE}.plist`;
  assert.deepEqual(read({ [user]: { VaricServer: ACME }, [machine]: { VaricServer: 'https://other.example' } }), { value: ACME, asked: [user] });
  assert.deepEqual(read({ [machine]: { VaricServer: ACME } }), { value: ACME, asked: [user, machine] });
  assert.equal(read({ [machine]: { Other: ACME } }).value, '');
  assert.equal(read({}).value, '');
  // Set but not readable as a server — the wrong type, a plist plutil cannot read, a reader
  // that throws — is UNREADABLE: locked, never quietly unlocked.
  assert.equal(read({ [user]: { VaricServer: 42 } }).value, mdm.UNREADABLE);
  assert.equal(read({ [user]: mdm.UNREADABLE, [machine]: { VaricServer: ACME } }).value, mdm.UNREADABLE);
  assert.equal(mdm.readManaged({ platform: 'darwin', bundleId: BUNDLE, user: 'ada', plist: () => { throw new Error('bad plist'); } }), mdm.UNREADABLE);
  // No bundle id: nowhere to look.
  assert.equal(mdm.readManaged({ platform: 'darwin', bundleId: '', user: 'ada', plist: () => assert.fail('read') }), '');
});

// `defaults write ai.varic.desktop VaricServer …` lands in ~/Library/Preferences, which this
// reader never opens: a user cannot lock their own app to a server of their choosing.
test('macOS: the user\'s own defaults are not a source', () => {
  const src = fs.readFileSync(require.resolve('../lib/server-mdm.js'), 'utf8');
  const code = src.split('\n').filter((l) => !l.trim().startsWith('//')).join('\n');
  assert.doesNotMatch(code, /getUserDefault|Library\/Preferences|systemPreferences/);
  const asked = [];
  mdm.readManaged({ platform: 'darwin', bundleId: BUNDLE, user: 'ada', plist: (f) => { asked.push(f); return null; } });
  for (const f of asked) assert.ok(f.startsWith('/Library/Managed Preferences/'), f);
});

test('macOS: the plist is read with plutil, only when it exists, with a timeout', () => {
  const calls = [];
  const data = mdm.readPlist('/Library/Managed Preferences/x.plist', {
    exists: () => true,
    run: (cmd, args, opts) => { calls.push([cmd, args, opts.timeout]); return JSON.stringify({ VaricServer: ACME }); },
  });
  assert.deepEqual(data, { VaricServer: ACME });
  assert.deepEqual(calls, [['/usr/bin/plutil', ['-convert', 'json', '-o', '-', '/Library/Managed Preferences/x.plist'], 3000]]);
  assert.equal(mdm.readPlist('/nope.plist', { exists: () => false, run: () => assert.fail('ran') }), null);
  for (const run of [() => { throw new Error('plutil: invalid'); }, () => 'not json']) {
    assert.equal(mdm.readPlist('/Library/Managed Preferences/x.plist', { exists: () => true, run }), mdm.UNREADABLE);
  }
});

test('Windows: reg.exe by absolute path, with a timeout; REG_SZ and REG_EXPAND_SZ, spaces kept', () => {
  const calls = [];
  const run = (out) => (cmd, args, opts) => { calls.push([cmd, args, opts.timeout, opts.windowsHide]); return out; };
  const out = (type, value) => `\r\nHKEY_LOCAL_MACHINE\\Software\\Policies\\Varic\r\n    Server    ${type}    ${value}\r\n\r\n`;
  assert.equal(mdm.readManaged({ platform: 'win32', env: { SystemRoot: 'D:\\Win' }, run: run(out('REG_SZ', ACME)) }), ACME);
  assert.deepEqual(calls[0], ['D:\\Win\\System32\\reg.exe', ['query', 'HKLM\\Software\\Policies\\Varic', '/v', 'Server'], 3000, true]);
  assert.equal(mdm.readManaged({ platform: 'win32', env: {}, run: run(out('REG_EXPAND_SZ', ACME)) }), ACME);
  assert.equal(calls[1][0], 'C:\\Windows\\System32\\reg.exe');
  assert.equal(mdm.readManaged({ platform: 'win32', env: {}, run: run(out('REG_SZ', ' https://a b ')) }), 'https://a b', 'inner spaces kept, so the value is refused whole');
  assert.equal(mdm.readManaged({ platform: 'win32', env: {}, run: run(out('REG_DWORD', '0x1')) }), '');
  assert.equal(mdm.readManaged({ platform: 'win32', env: {}, run: () => { throw new Error('ERROR: not found'); } }), '');
});

test('Linux: /etc/varic/policy.json `server`; missing is none, there but broken is UNREADABLE', () => {
  const policy = (text) => (file) => { assert.equal(file, '/etc/varic/policy.json'); return text; };
  const fail = (code) => () => { throw Object.assign(new Error(code), { code }); };
  assert.equal(mdm.readManaged({ platform: 'linux', readFile: policy(JSON.stringify({ server: ACME })) }), ACME);
  assert.equal(mdm.readManaged({ platform: 'linux', readFile: policy(JSON.stringify({ other: 1 })) }), '');
  assert.equal(mdm.readManaged({ platform: 'linux', readFile: fail('ENOENT') }), '');
  for (const read of [policy('{oops'), policy('null'), policy('"x"'), policy(JSON.stringify({ server: 42 })), fail('EACCES')]) {
    assert.equal(mdm.readManaged({ platform: 'linux', readFile: read }), mdm.UNREADABLE);
  }
});

test('UNREADABLE is not a server address, so it locks', () => {
  assert.equal(require('../lib/server').canonical(mdm.UNREADABLE), null);
});
