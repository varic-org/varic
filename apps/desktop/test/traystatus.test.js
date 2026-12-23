const { test } = require('node:test');
const assert = require('node:assert');
const { statusLine, trayTitle } = require('../lib/traystatus');

test('statusLine: up', () => {
  const snap = { orchestrator: { status: 'up' }, runners: { 'box:1': {} } };
  assert.equal(statusLine(snap), 'Server ● up');
  assert.equal(trayTitle(snap), '●');
});

test('statusLine: down', () => {
  const snap = { orchestrator: { status: 'down' }, runners: {} };
  assert.equal(statusLine(snap), 'Server ○ down');
  assert.equal(trayTitle(snap), '');
});

test('statusLine: starting uses hollow glyph + verbatim word', () => {
  const snap = { orchestrator: { status: 'starting' } };
  assert.equal(statusLine(snap), 'Server ○ starting');
  assert.equal(trayTitle(snap), '');
});

test('statusLine: null snapshot treated as down', () => {
  assert.equal(statusLine(null), 'Server ○ down');
  assert.equal(statusLine(undefined), 'Server ○ down');
  assert.equal(trayTitle(null), '');
});
