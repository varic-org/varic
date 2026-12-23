// Build-time baked config for the packaged app: the environment lane and the shared
// voice/feedback token. scripts/before-pack.js writes lib/build-config.generated.js at build
// time (gitignored); this reads it back. Kept in lib/ (not inline in main.js) so the
// resolution logic is unit-testable under `node --test`.

// The baked token, or '' when the generated file is absent (dev / not baked).
// requireFn is injectable for tests; the default resolves './build-config.generated'
// relative to THIS module (lib/), which is where before-pack.js writes it.
function readBakedVoiceToken(requireFn = require) {
  try {
    const baked = requireFn('./build-config.generated');
    return (baked && baked.voiceToken) || '';
  } catch {
    return ''; // not baked (dev)
  }
}

// The token the server sends as X-Voice-Token when it forwards in-app feedback to the hosted
// server. A shell VOICE_TOKEN (dev) WINS over the baked file (packaged); '' when neither is
// present. Returned to main.js and passed ONLY into the server's env (lib/backend/launch.js)
// — never hydrated into the global process.env, so it can't leak into the worker + the
// untrusted customer-repo subprocesses the worker spawns.
function resolveVoiceToken(env = process.env, readBaked = readBakedVoiceToken) {
  return (env && env.VOICE_TOKEN) || readBaked() || '';
}

// ── environment lane ────────────────────────────────────────────────────────

const { DEFAULT_DEV_LANE, resolveEnvironment, withOtaUrls } = require('./environments');

// The lane ROW baked at build time ({ env, apiUrl, otaBase, label }), or null when
// absent (dev / not baked). before-pack.js bakes the resolved row, not just the lane
// name: a packaged app has no build environment left to resolve a name against.
function readBakedLane(requireFn = require) {
  try {
    const baked = requireFn('./build-config.generated');
    return baked && baked.env ? baked : null;
  } catch {
    return null;
  }
}

// The build's DEFAULT server — what lib/server.js falls back to when no server is managed
// or chosen. The server itself changes only through a confirmed switch or MDM (lib/server.js).
//
// Precedence is INVERTED relative to the voice token, deliberately. A packaged app's
// default is the baked lane and ONLY the baked lane: no environment variable moves a
// shipped build to another server, or "which account database is this customer in"
// becomes ambient state. (It also could not read one — a Finder launch has a stripped env.)
//
// Unpackaged, VARIC_ENV wins and the default is `local`: a developer's machine talks
// to their own docker stack, never to UAT's real data and account table.
function resolveLane({ packaged, env = process.env, readBaked = readBakedLane } = {}) {
  if (packaged) {
    const baked = readBaked();
    if (!baked || !baked.env) {
      throw new Error(
        'buildconfig: packaged build has no baked environment — scripts/before-pack.js '
        + 'must run with VARIC_ENV set. Refusing to guess which backend to talk to.'
      );
    }
    // Production alone has no server: it asks on first launch (lib/environments.js).
    if (!baked.apiUrl && baked.env !== 'production') {
      throw new Error(
        `buildconfig: baked lane ${JSON.stringify(baked.env)} carries no API url — the build `
        + 'ran without its VARIC_LANE_* hosts. Refusing to guess which backend to talk to.'
      );
    }
    return withOtaUrls(baked.env, {
      apiUrl: baked.apiUrl, otaBase: baked.otaBase || null, label: baked.label || '',
    });
  }
  return resolveEnvironment((env && env.VARIC_ENV) || DEFAULT_DEV_LANE, env);
}

// The app's bundle id (package.json `build.appId`): where an MDM profile is installed
// (lib/server-mdm.js). Packaged it is BAKED: electron-builder strips `build` from the
// package.json it ships, so reading it there throws. From source, package.json is whole.
function readAppId(requireFn = require) {
  try {
    const baked = requireFn('./build-config.generated');
    if (baked && baked.appId) return baked.appId;
  } catch { /* not baked (dev) */ }
  try {
    const pkg = requireFn('../package.json');
    return (pkg && pkg.build && pkg.build.appId) || '';
  } catch {
    return '';
  }
}

module.exports = { readBakedVoiceToken, resolveVoiceToken, readBakedLane, resolveLane, readAppId };
