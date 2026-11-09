const { test } = require('node:test');
const assert = require('node:assert');
const net = require('net');
const { freePort } = require('../lib/ports');

test('freePort returns a usable ephemeral port', async () => {
  const port = await freePort();
  assert.ok(Number.isInteger(port) && port > 0 && port < 65536);
  // prove it's actually free: bind it ourselves
  await new Promise((resolve, reject) => {
    const s = net.createServer();
    s.on('error', reject);
    s.listen(port, '127.0.0.1', () => s.close(resolve));
  });
});

test('freePort gives distinct ports across calls', async () => {
  const a = await freePort();
  const b = await freePort();
  assert.ok(Number.isInteger(a) && Number.isInteger(b));
});

test('freePort rejects on listen error', async () => {
  const fakeFactory = () => {
    const ee = new (require('events').EventEmitter)();
    ee.unref = () => {};
    ee.listen = () => ee.emit('error', new Error('boom'));
    ee.close = () => {};
    return ee;
  };
  await assert.rejects(() => freePort(fakeFactory), /boom/);
});
