'use strict';
// Process and port bookkeeping for smoke_backend.js: what is running under a pid, what is
// still alive, what is listening. Split out to keep the smoke under the file-size ceiling.
const net = require('net');
const { execFileSync } = require('child_process');

const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

// [pid, ppid, command] of every process; then everything started under `roots`.
function processTable() {
  return execFileSync('/bin/ps', ['-axo', 'pid=,ppid=,command=']).toString().trim().split('\n')
    .map((l) => l.trim().match(/^(\d+)\s+(\d+)\s+(.*)$/)).filter(Boolean).map((m) => [Number(m[1]), Number(m[2]), m[3]]);
}
function descendants(roots, table = processTable()) {
  const all = new Set(roots);
  for (let size = -1; size !== all.size;) {
    size = all.size;
    for (const [pid, ppid] of table) if (all.has(ppid)) all.add(pid);
  }
  return [...all];
}
const alive = (pid) => { try { process.kill(pid, 0); return true; } catch (e) { return e.code === 'EPERM'; } };
const listening = (port) => new Promise((resolve) => {
  const sock = net.connect({ port, host: '127.0.0.1' });
  sock.once('connect', () => { sock.destroy(); resolve(true); }).once('error', () => resolve(false));
});
async function goneWithin(pids, ms) {
  const deadline = Date.now() + ms;
  while (Date.now() < deadline && pids.some(alive)) await sleep(100);
  return pids.filter(alive);
}

module.exports = { sleep, processTable, descendants, alive, listening, goneWithin };
