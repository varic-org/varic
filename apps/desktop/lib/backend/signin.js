// One-click Claude sign-in for something that exists — a project, or the workspace (just me,
// on this computer): `claude setup-token` in the browser, then `store(token)` from MAIN. One
// capture per `slot` at a time; cancel aborts it. The token is never returned and never logged.
const hostenv = require('../hostenv');
const tokencapture = require('../tokencapture');

const open = new Map(); // slot -> AbortController

async function capture(ctx, slot, store) {
  if (open.has(slot)) return { ok: false, error: 'Already connecting — finish or cancel the open one first.' };
  const controller = new AbortController();
  open.set(slot, controller);
  try {
    const res = await tokencapture.captureSetupToken({
      claudeCmd: hostenv.claudeCmd(ctx.packaged), env: process.env, signal: controller.signal,
    });
    if (!res.ok) return { ok: false, error: res.reason, code: res.code };
    return await store(res.token);
  } finally {
    open.delete(slot);
  }
}

function cancel(slot) {
  const controller = open.get(slot);
  if (controller) controller.abort();
  return { ok: true };
}

module.exports = { capture, cancel };
