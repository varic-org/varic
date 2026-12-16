const { test } = require('node:test');
const assert = require('node:assert');
const { build } = require('../package.json');

// electron-builder (@electron/osx-sign) codesigns, one Apple timestamp at a time, every file
// that looks binary — 254 of them data (.pak, icudtl.dat, PNGs), 5.5 minutes. Their bundle's
// own signature seals them; signing them alone does nothing. signIgnore skips them, and must
// never skip a Mach-O file or a bundle: those are what the app's signature is made of.
const ignored = (p) => build.mac.signIgnore.some((re) => new RegExp(re).test(p));
const APP = '/Users/runner/work/x/apps/desktop/dist/mac-arm64/Varic UAT.app';
const FW = `${APP}/Contents/Frameworks/Electron Framework.framework`;

test('signIgnore skips the data files a bundle signature already seals', () => {
  for (const p of [
    `${FW}/Versions/A/Resources/resources.pak`,
    `${FW}/Resources/en.lproj/locale.pak`,
    `${FW}/Versions/Current/Resources/icudtl.dat`,
    `${FW}/Versions/A/Resources/v8_context_snapshot.arm64.bin`,
    `${FW}/Versions/A/Resources/v8_context_snapshot.x86_64.bin`,
    `${FW}/Resources/MainMenu.nib`,
    `${APP}/Contents/Resources/app.asar`,
    `${APP}/Contents/Resources/icon.icns`,
    `${APP}/Contents/Resources/assets/trayTemplate@2x.png`,
    `${APP}/Contents/Resources/py/frontend/dist/favicon.ico`,
  ]) {
    assert.ok(ignored(p), p);
  }
});

test('signIgnore never skips a Mach-O file or a bundle', () => {
  for (const p of [
    APP,
    `${APP}/Contents/MacOS/Varic UAT`,
    FW,
    `${FW}/Versions/A/Electron Framework`,
    `${FW}/Versions/A/Helpers/chrome_crashpad_handler`,
    `${FW}/Versions/A/Libraries/libffmpeg.dylib`,
    `${APP}/Contents/Frameworks/Varic UAT Helper (Renderer).app`,
    `${APP}/Contents/Frameworks/Varic UAT Helper (Renderer).app/Contents/MacOS/Varic UAT Helper (Renderer)`,
    `${APP}/Contents/Frameworks/Squirrel.framework/Versions/A/Resources/ShipIt`,
    `${APP}/Contents/Frameworks/Mantle.framework/Versions/A/Mantle`,
    `${APP}/Contents/Resources/app.asar.unpacked/node_modules/x/build/Release/x.node`,
  ]) {
    assert.ok(!ignored(p), p);
  }
});
