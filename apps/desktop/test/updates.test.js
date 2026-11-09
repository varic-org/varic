// Where the two update channels poll (lib/updates.js): a packaged app, its chosen server's signed
// manifests and nothing an environment variable says; a source run, only the variable.
//
// Run: npm test --prefix apps/desktop
const { test } = require('node:test');
const assert = require('node:assert/strict');

const { feedUrl } = require('../lib/updates');

const OWN = 'https://varic.acme.com/desktop/ui-manifest.json';
const ENV = { VARIC_UI_MANIFEST_URL: 'https://elsewhere.example/ui-manifest.json' };

test('packaged: the chosen server\'s feed, whatever the environment says', () => {
  assert.equal(feedUrl({ packaged: true }, 'VARIC_UI_MANIFEST_URL', OWN, ENV), OWN);
  assert.equal(feedUrl({ packaged: true }, 'VARIC_UI_MANIFEST_URL', null, ENV), null, 'a server with no feed never self-updates');
});

test('from source: the variable, or nothing — dev never polls on its own', () => {
  assert.equal(feedUrl({ packaged: false }, 'VARIC_UI_MANIFEST_URL', OWN, ENV), ENV.VARIC_UI_MANIFEST_URL);
  assert.equal(feedUrl({ packaged: false }, 'VARIC_UI_MANIFEST_URL', OWN, {}), undefined);
});
