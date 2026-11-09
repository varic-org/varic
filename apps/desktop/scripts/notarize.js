// electron-builder afterSign hook: Apple Developer ID notarization + stapling.
//
// Notarization needs Apple credentials at RELEASE time. When they're absent
// (dev/local builds, a credential-less build), this MUST skip LOUD but NOT
// fail — the build still produces a signed (Developer ID if a cert is present,
// else ad-hoc) .app/.dmg. When credentials ARE present it notarizes via Apple's
// notarytool and staples (@electron/notarize staples the .app on success); a
// real notarization failure is allowed to propagate so the release fails fast.
//
// Two credential modes are supported. API-key mode is PREFERRED (and what CI
// uses): the key is a TEAM-level App Store Connect credential, not tied to one
// person's Apple ID or app-specific password, so it can be shared/rotated
// without breaking when an individual's password changes.
//
//   (A) App Store Connect API key — set all three:
//         APPLE_API_KEY      — filesystem path to the .p8 private key
//         APPLE_API_KEY_ID   — the key's Key ID   (e.g. ABCDE12345)
//         APPLE_API_ISSUER   — the Issuer ID (UUID)
//
//   (B) Apple ID + app-specific password (legacy, personal) — set all three:
//         APPLE_ID                     — Apple Developer account email
//         APPLE_APP_SPECIFIC_PASSWORD  — app-specific password (appleid.apple.com)
//         APPLE_TEAM_ID                — 10-char Developer Team ID
//
// A "Developer ID Application" cert must also be available — in the keychain
// (local builds) or via CSC_LINK/CSC_KEY_PASSWORD (CI). No secret is hardcoded;
// everything comes from the environment.

const BANNER = '='.repeat(72);

exports.default = async function notarizing(context) {
  const { electronPlatformName, appOutDir } = context;
  if (electronPlatformName !== 'darwin') return;

  const appName = context.packager.appInfo.productFilename;
  const appPath = `${appOutDir}/${appName}.app`;

  // Mode A — App Store Connect API key (preferred; used by CI).
  const apiKey = process.env.APPLE_API_KEY;
  const apiKeyId = process.env.APPLE_API_KEY_ID;
  const apiIssuer = process.env.APPLE_API_ISSUER;
  const haveApiKey = Boolean(apiKey && apiKeyId && apiIssuer);

  // Mode B — Apple ID + app-specific password (legacy, personal).
  const appleId = process.env.APPLE_ID;
  const appleIdPassword = process.env.APPLE_APP_SPECIFIC_PASSWORD;
  const teamId = process.env.APPLE_TEAM_ID;
  const haveAppleId = Boolean(appleId && appleIdPassword && teamId);

  if (!haveApiKey && !haveAppleId) {
    console.warn(`\n${BANNER}`);
    console.warn('NOTARIZATION SKIPPED — no Apple credentials in the environment.');
    console.warn('The .app is signed (Developer ID if a cert was available, else');
    console.warn('ad-hoc) but NOT notarized. macOS Gatekeeper will report downloaded');
    console.warn('copies as "damaged & can\'t be opened" on other Macs.');
    console.warn('To notarize, set EITHER of these credential groups:');
    console.warn('  • APPLE_API_KEY + APPLE_API_KEY_ID + APPLE_API_ISSUER   (preferred)');
    console.warn('  • APPLE_ID + APPLE_APP_SPECIFIC_PASSWORD + APPLE_TEAM_ID');
    console.warn('(a "Developer ID Application" cert must also be present.)');
    console.warn(`${BANNER}\n`);
    return; // do NOT throw — credential-less builds must still succeed
  }

  // The x64 leg builds under Rosetta, where the CI Mac's `xcrun --find notarytool` fails
  // although the arm64 leg on the same Mac notarizes. @electron/notarize finds notarytool
  // and staples through `xcrun` on PATH whatever path it is given, so put a native xcrun first.
  const { execFileSync } = require('child_process');
  let translated = '0';
  try { translated = execFileSync('sysctl', ['-n', 'sysctl.proc_translated'], { encoding: 'utf8' }).trim(); } catch { /* not a Mac that knows Rosetta */ }
  if (translated === '1') {
    const fs = require('fs');
    const os = require('os');
    const path = require('path');
    const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'varic-xcrun-'));
    fs.writeFileSync(path.join(dir, 'xcrun'), '#!/bin/sh\nexec /usr/bin/arch -arm64 /usr/bin/xcrun "$@"\n', { mode: 0o755 });
    process.env.PATH = `${dir}:${process.env.PATH}`;
    console.log('Under Rosetta: running xcrun as arm64 for notarytool and stapler');
  }

  const { notarize } = require('@electron/notarize');
  const credentials = haveApiKey
    ? { appleApiKey: apiKey, appleApiKeyId: apiKeyId, appleApiIssuer: apiIssuer }
    : { appleId, appleIdPassword, teamId };

  console.log(
    `Notarizing ${appPath} with Apple notarytool `
    + `(${haveApiKey ? 'App Store Connect API key' : 'Apple ID'}) — this can take several minutes…`,
  );
  await notarize({ tool: 'notarytool', appPath, ...credentials });
  console.log('Notarization + stapling complete.');
};
