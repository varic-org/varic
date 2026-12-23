// SIGTERM to the app stops its children the way Cmd+Q does (e2e 2026-09-28: `kill <electron>`
// left the server and its children reparented to PID 1, still listening).
//
// A real parent process holding a real Supervisor over a real child; the test signals the
// PARENT and asserts the CHILD is gone.
const { test } = require('node:test');
const assert = require('node:assert');
const { spawn } = require('child_process');
const path = require('path');

const SUPERVISOR = path.join(__dirname, '..', 'lib', 'supervisor.js');

function alive(pid) {
  try { process.kill(pid, 0); return true; } catch { return false; }
}

async function goneWithin(pid, ms) {
  const end = Date.now() + ms;
  while (Date.now() < end) {
    if (!alive(pid)) return true;
    await new Promise((r) => setTimeout(r, 50));
  }
  return false;
}

for (const sig of ['SIGTERM', 'SIGINT']) {
  test(`${sig} to the app stops every supervised child, then exits`, async () => {
    const script = `
      const { Supervisor, quitOnSignals } = require(${JSON.stringify(SUPERVISOR)});
      const sup = new Supervisor({ serverSpec: { command: process.execPath, args: ['-e', 'setInterval(() => {}, 1000)'], env: process.env, cwd: process.cwd() } });
      sup.start();
      quitOnSignals(() => sup.stop().then(() => process.exit(0)));
      console.log(sup.server.proc.pid);
      setInterval(() => {}, 1000);
    `;
    const app = spawn(process.execPath, ['-e', script], { stdio: ['ignore', 'pipe', 'inherit'] });
    const childPid = await new Promise((resolve) => app.stdout.once('data', (d) => resolve(Number(String(d).trim()))));
    try {
      assert.ok(alive(childPid));
      const exited = new Promise((resolve) => app.once('exit', (code) => resolve(code)));
      app.kill(sig);
      assert.strictEqual(await exited, 0, 'the app exits cleanly after the teardown');
      assert.ok(await goneWithin(childPid, 3000), 'the server outlived the app');
    } finally {
      try { process.kill(childPid, 'SIGKILL'); } catch { /* already gone */ }
    }
  });
}
