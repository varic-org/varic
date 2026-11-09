// The tray icon. macOS themes a template glyph light or dark; nothing else does, and that
// glyph is black on a dark Linux panel or Windows taskbar — an icon nobody can see.
const { test } = require('node:test');
const assert = require('node:assert');
const fs = require('fs');
const path = require('path');

const { trayIconPath } = require('../lib/menus');

const ctx = { appRoot: path.resolve(__dirname, '..') };

test('macOS takes the template glyph; Linux and Windows take the app mark', () => {
  assert.equal(path.basename(trayIconPath(ctx, 'darwin')), 'trayTemplate.png');
  assert.equal(path.basename(trayIconPath(ctx, 'linux')), 'tray.png');
  assert.equal(path.basename(trayIconPath(ctx, 'win32')), 'tray.png');
});

test('every icon the app names is a file it ships', () => {
  for (const platform of ['darwin', 'linux', 'win32']) assert.ok(fs.existsSync(trayIconPath(ctx, platform)), platform);
  // The Linux window's icon (lib/window.js), and the launcher's (lib/linuxdesktop.js).
  assert.ok(fs.existsSync(path.join(ctx.appRoot, 'assets', 'icon.png')));
});
