// The title-bar CSS the shell injects on macOS: the HEADER clears the traffic lights and drags.
// It used to say `nav {…}`, which also padded the workspace rail (an 80px <nav>) by 82px, so its
// icons sat over the chat list ("earch chats…"), and made every section list a drag region.
// The header is the one <nav> with no aria-label; every other one names itself.
//
// Run: node --test  (from apps/desktop)
const { test } = require('node:test');
const assert = require('node:assert/strict');
const { TITLE_BAR_CSS } = require('../lib/webui');

test('only the header nav is padded and dragged', () => {
  assert.match(TITLE_BAR_CSS, /nav:not\(\[aria-label\]\) \{ padding-left: 82px/);
  assert.doesNotMatch(TITLE_BAR_CSS, /(^|\n)\s*nav \{/);
  assert.match(TITLE_BAR_CSS, /nav:not\(\[aria-label\]\) button/);
});

// The sign-in's root drags the window, and a drag region swallows real clicks on any view laid
// over it — the "Change server" strip did nothing on click (a debugger click still worked).
test('the sign-in leaves a no-drag hole over the Change server strip', () => {
  const { STRIP } = require('../lib/serverchoose');
  const hole = TITLE_BAR_CSS.match(/#root:not\(:has\(nav\)\)::after \{([^}]*)\}/);
  assert.ok(hole, 'no hole rule');
  assert.match(hole[1], /-webkit-app-region: no-drag/);
  assert.match(hole[1], /bottom: 0/);
  assert.ok(Number(hole[1].match(/width: (\d+)px/)[1]) >= STRIP.width);
  assert.ok(Number(hole[1].match(/height: (\d+)px/)[1]) >= STRIP.height + STRIP.bottom);
});

// The shell's own pages (the server chooser, "can't reach") fill their one button in the app's
// palette — Iris is the default, so an unknown palette is Iris, never Classic's green.
test('shell buttons take the palette accent, Iris by default', () => {
  const { accent } = require('../lib/backend/page');
  assert.deepEqual(accent(false, null), { bg: '#5E5CE6', fg: '#ffffff' });
  assert.deepEqual(accent(true, 'iris'), { bg: '#7D7AFF', fg: '#101040' });
  assert.equal(accent(false, 'classic').bg, '#4a7c59');
  const { chooserUrl } = require('../lib/serverchoose');
  const page = decodeURIComponent(chooserUrl({ dark: true, defaultName: 'Varic Cloud', defaultHost: 'varic.ai', own: '' }));
  assert.match(page, /#go\{background:#7D7AFF;color:#101040\}/);
});
