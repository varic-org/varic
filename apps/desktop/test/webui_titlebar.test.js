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

test('and one over Back', () => {
  const { BACK } = require('../lib/serverchoose');
  const hole = TITLE_BAR_CSS.match(/#root:not\(:has\(nav\)\)::before \{([^}]*)\}/);
  assert.ok(hole, 'no hole rule');
  assert.match(hole[1], /-webkit-app-region: no-drag/);
  const px = (k) => Number(hole[1].match(new RegExp(`${k}: (\\d+)px`))[1]);
  assert.ok(px('left') <= BACK.left && px('top') <= BACK.top);
  assert.ok(px('left') + px('width') >= BACK.left + BACK.width && px('top') + px('height') >= BACK.top + BACK.height);
});

// The shell's own pages (the server chooser, "can't reach") fill their one button in the app's
// palette — Iris is the default, so an unknown palette is Iris, never Classic's green.
test('shell buttons are the app’s filled button: light text in both modes, Iris by default', () => {
  const { accent } = require('../lib/backend/page');
  assert.deepEqual(accent(false, null), { bg: '#5E5CE6', fg: '#FFFFFF' });
  assert.deepEqual(accent(true, 'iris'), { bg: '#5E5CE6', fg: '#FFFFFF' });
  assert.deepEqual(accent(false, 'classic'), { bg: '#3D7A58', fg: '#F4F5F6' });
  assert.deepEqual(accent(true, 'classic'), { bg: '#3D7A58', fg: '#F4F5F6' });
  const { chooserUrl } = require('../lib/serverchoose');
  const page = decodeURIComponent(chooserUrl({ dark: true, defaultName: 'uat.varic.example', defaultHost: 'uat.varic.example', own: '' }));
  assert.match(page, /#go\{background:#5E5CE6;color:#FFFFFF\}/);
});

// The whole chooser, not only its button: ground, ink and the error line follow the palette.
test('the server chooser is drawn in the chosen palette', () => {
  const { chooserUrl } = require('../lib/serverchoose');
  const page = (o) => decodeURIComponent(chooserUrl({ defaultName: 'uat.varic.example', defaultHost: 'uat.varic.example', own: '', ...o }));
  assert.match(page({ dark: false }), /background:#FDFDFE;color:#171A2C/);
  assert.match(page({ dark: false }), /\.opt\{[^}]*background:#EDEEF4/, 'an option is a fill, not a hairline colour');
  assert.match(page({ dark: true, palette: 'iris' }), /background:#0F1017;color:#EDEEF5/);
  assert.match(page({ dark: false, palette: 'classic' }), /background:#FFFFFF;color:#151310/);
  const classicDark = page({ dark: true, palette: 'classic' });
  assert.match(classicDark, /background:#0F1113;color:#E4E6E9/);
  assert.match(classicDark, /#go\{background:#3D7A58;color:#F4F5F6\}/);
  assert.match(classicDark, /#msg\{[^}]*color:#D94F47\}/);
  assert.match(classicDark, /\.opt\{[^}]*background:#232830/);
});
