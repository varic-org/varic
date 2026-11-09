const { test } = require('node:test');
const assert = require('node:assert');
const { statusLine, trayTitle } = require('../lib/traystatus');

test('statusLine: up with multiple runners', () => {
  const snap = { orchestrator: { status: 'up' }, runners: { 1: {}, 2: {} } };
  assert.equal(statusLine(snap), 'Server ● up · 2 runners');
  assert.equal(trayTitle(snap), '●');
});

test('statusLine: up with one runner (singular)', () => {
  const snap = { orchestrator: { status: 'up' }, runners: { 7: {} } };
  assert.equal(statusLine(snap), 'Server ● up · 1 runner');
});

test('statusLine: down with zero runners', () => {
  const snap = { orchestrator: { status: 'down' }, runners: {} };
  assert.equal(statusLine(snap), 'Server ○ down · 0 runners');
  assert.equal(trayTitle(snap), '');
});

test('statusLine: starting uses hollow glyph + verbatim word', () => {
  const snap = { orchestrator: { status: 'starting' }, runners: { 1: {} } };
  assert.equal(statusLine(snap), 'Server ○ starting · 1 runner');
  assert.equal(trayTitle(snap), '');
});

test('statusLine: null snapshot treated as fully down', () => {
  assert.equal(statusLine(null), 'Server ○ down · 0 runners');
  assert.equal(statusLine(undefined), 'Server ○ down · 0 runners');
  assert.equal(trayTitle(null), '');
});

test('statusLine: missing runners object', () => {
  const snap = { orchestrator: { status: 'up' } };
  assert.equal(statusLine(snap), 'Server ● up · 0 runners');
});

// The box agent is a child beside the runners ('box:<id>', lib/backend/children.js), not one.
test('statusLine: the box agent is not counted as a runner', () => {
  const snap = { orchestrator: { status: 'up' }, runners: { 7: {}, 'box:1': {} } };
  assert.equal(statusLine(snap), 'Server ● up · 1 runner');
  assert.equal(statusLine({ orchestrator: { status: 'up' }, runners: { 'box:1': {} } }), 'Server ● up · 0 runners');
});
