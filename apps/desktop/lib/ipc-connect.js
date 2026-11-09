// CREATE-time "connect Claude": the one-click `claude setup-token` capture for a project
// that does not exist yet, and the MAIN-process slot that holds the token until add-project
// (lib/backend/django.js) stores it on the freshly-minted project id. The per-project
// connect, for a project that exists, is in django.js beside the store it writes to.
//
// SECURITY: nothing captured here is ever returned to the renderer or logged. The handlers
// resolve a sanitized { ok } / { ok, error, code } only. The slot is exported as an OBJECT
// (never as its contents) so django.js can take() from the same instance.
// NO ELECTRON require — `app.isPackaged` arrives through ctx.
const hostenv = require('./hostenv');
const tokencapture = require('./tokencapture');
const { PendingTokenSlot } = require('./pendingtoken');

// Single slot: create is modal+serial. MEMORY ONLY, never logged.
const pendingToken = new PendingTokenSlot();
let controller = null; // an in-flight capture

async function generateSubscriptionTokenPending(ctx) {
  if (controller) return { ok: false, error: 'Already connecting — finish or cancel the open one first.' };
  const mine = new AbortController();
  controller = mine;
  try {
    // Bundled claude when there is one (packaged, or a dev checkout dev.sh staged),
    // else system claude on PATH — hostenv.bundledCmd guards the existence.
    const res = await tokencapture.captureSetupToken({
      claudeCmd: hostenv.claudeCmd(ctx.packaged), env: process.env, signal: mine.signal,
    });
    if (!res.ok) return { ok: false, error: res.reason, code: res.code }; // sanitized; never the token
    pendingToken.set(res.token);
    return { ok: true }; // NO token in the result
  } finally {
    controller = null;
  }
}

// Cancel an in-flight CREATE-time capture AND/OR drop a captured-but-unused token
// (modal cancel). Idempotent.
async function cancelPendingToken() {
  if (controller) controller.abort();
  pendingToken.clear();
  return { ok: true };
}

module.exports = { pendingToken, generateSubscriptionTokenPending, cancelPendingToken };
