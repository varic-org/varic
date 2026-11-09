// `open-external` is renderer-supplied input reaching shell.openExternal, and it had NO
// test while its body sat inline in main.js. These are the refusals that matter.
const { test } = require('node:test');
const assert = require('node:assert');
const { openExternalUrl } = require('../lib/externalurl');

const spy = () => {
  const calls = [];
  const fn = async (href) => { calls.push(href); };
  return { fn, calls };
};

test('an https url is opened, normalized', async () => {
  const { fn, calls } = spy();
  assert.deepEqual(await openExternalUrl('https://varic.ai/desktop/', fn), { ok: true });
  assert.deepEqual(calls, ['https://varic.ai/desktop/']);
});

test('the scheme check is case-insensitive, because new URL normalizes it', async () => {
  const { fn, calls } = spy();
  assert.deepEqual(await openExternalUrl('HTTPS://varic.ai/x', fn), { ok: true });
  assert.equal(calls[0], 'https://varic.ai/x');
});

test('every non-https scheme is refused and nothing is launched', async () => {
  for (const url of [
    'http://varic.ai',            // plaintext
    'file:///etc/passwd',         // local file
    'javascript:alert(1)',
    'varic://open?project_id=1',  // our OWN scheme — this door is outbound only
    'ms-msdt:/id',                // the class of registered-app scheme that has been abused
  ]) {
    const { fn, calls } = spy();
    const res = await openExternalUrl(url, fn);
    assert.deepEqual(res, { ok: false, error: 'Invalid URL.' }, url);
    assert.equal(calls.length, 0, `must not launch ${url}`);
  }
});

test('unparseable input is refused, and nothing is launched', async () => {
  for (const url of ['https:', '', 'not a url', null, undefined, 'https://']) {
    const { fn, calls } = spy();
    const res = await openExternalUrl(url, fn);
    assert.equal(res.ok, false, String(url));
    assert.equal(calls.length, 0);
  }
});

test('an embedded newline is STRIPPED, not rejected — and the scheme still holds', async () => {
  // Pinning what the parser really does, because main.js claimed the opposite: it said
  // `new URL` "rejects embedded CRLF/control chars". It does not — the WHATWG parser
  // removes them and carries on. That is still safe, and this test says why: the scheme is
  // parsed first and independently, so the smuggled `file:` ends up as part of the HOST of
  // an https url and never as the protocol. What must never happen is a launch with a
  // non-https protocol; that is the assertion below.
  const { fn, calls } = spy();
  const res = await openExternalUrl('https:/\nfile:///etc/passwd', fn);
  assert.deepEqual(res, { ok: true });
  assert.equal(calls[0], 'https://file///etc/passwd');
  assert.ok(calls[0].startsWith('https://'), 'a stripped url must still be https');
});
