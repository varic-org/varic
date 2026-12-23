// Process supervision for the backend server + the worker agents beside it. No Electron — uses
// child_process, with an injectable spawn so the lifecycle/shutdown logic is
// testable under `node --test` with a fake spawn. Electron main wires the real
// child_process.spawn and forwards log lines to the renderer.
const { spawn: realSpawn } = require('child_process');
const { EventEmitter } = require('events');

const RING = 400; // log lines kept in memory per child for the dashboard tail

// Windows has no SIGTERM. `proc.kill()` there is TerminateProcess whatever signal it is
// handed: the one process ends at once, no handler runs in it, and everything IT started — an
// agent's model CLI, the server's Chromium — lives on, because a Windows child does not die
// with its parent and there is no process group to signal. So the tree is ended by name while
// its root is still there to be found: `taskkill /T` walks parent ids, and a root that is
// already gone has no tree. services/proc_core/tether.py does the same when the app dies
// without getting here. If taskkill cannot even be started, the root is ended the old way.
function killTreeWindows(proc, spawnFn = realSpawn) {
  const taskkill = spawnFn('taskkill', ['/PID', String(proc.pid), '/T', '/F'], { stdio: 'ignore', windowsHide: true });
  taskkill.on('error', () => {
    try { proc.kill(); } catch { /* already gone */ }
  });
}

// One supervised child: start/stop, captured stdout+stderr, up/down status.
class Child extends EventEmitter {
  constructor(name, { command, args, env, cwd }, spawnFn = realSpawn) {
    super();
    this.name = name;
    this.spec = { command, args, env, cwd };
    this._spawn = spawnFn;
    this.proc = null;
    this.status = 'down'; // 'down' | 'starting' | 'up' | 'exited'
    this.exitCode = null;
    this.exitSignal = null; // signal that killed it (when exitCode is null)
    this.logs = [];
    this._stopping = false;
  }

  _log(line, stream) {
    for (const l of String(line).split('\n')) {
      if (!l) continue;
      const entry = { stream, line: l, ts: Date.now() };
      this.logs.push(entry);
      if (this.logs.length > RING) this.logs.shift();
      this.emit('log', entry);
    }
  }

  start() {
    if (this.proc) return; // idempotent — already running
    this._stopping = false;
    this.exitCode = null;
    this.exitSignal = null;
    this.status = 'starting';
    const { command, args, env, cwd } = this.spec;
    const proc = this._spawn(command, args, { env, cwd });
    this.proc = proc;
    this.status = 'up';
    if (proc.stdout) proc.stdout.on('data', (d) => this._log(d, 'stdout'));
    if (proc.stderr) proc.stderr.on('data', (d) => this._log(d, 'stderr'));
    proc.on('error', (e) => {
      this._log(`[supervisor] ${this.name} spawn error: ${e.message}`, 'stderr');
      this.status = 'exited';
      this.proc = null;
      this.emit('status', this.status);
    });
    proc.on('exit', (code, signal) => {
      this.exitCode = code;
      this.exitSignal = signal;
      this.status = 'exited';
      this.proc = null;
      this._log(`[supervisor] ${this.name} exited (code=${code} signal=${signal})`, 'stderr');
      this.emit('status', this.status);
    });
    this.emit('status', this.status);
  }

  // Graceful: SIGTERM, then SIGKILL after timeout if still alive. Returns a
  // promise that resolves once the process is gone (or immediately if down).
  //
  // On Windows there is no graceful half: the whole tree is ended at once (killTreeWindows).
  // The timer stays as the fallback for a tree kill that itself did nothing.
  stop({
    timeoutMs = 5000, setTimer = setTimeout, clearTimer = clearTimeout,
    platform = process.platform, killTree = killTreeWindows,
  } = {}) {
    const proc = this.proc;
    if (!proc) {
      this.status = 'down';
      return Promise.resolve();
    }
    this._stopping = true;
    return new Promise((resolve) => {
      let killTimer = null;
      const done = () => {
        if (killTimer) clearTimer(killTimer);
        this.status = 'down';
        resolve();
      };
      proc.once('exit', done);
      try {
        if (platform === 'win32') killTree(proc);
        else proc.kill('SIGTERM');
      } catch {
        // kill failed (e.g. EPERM) and the exit handler will never fire — drop the
        // handle so a later start() can recover instead of short-circuiting.
        this.proc = null;
        return done();
      }
      killTimer = setTimer(() => {
        try {
          proc.kill('SIGKILL');
        } catch {
          /* already gone */
        }
      }, timeoutMs);
    });
  }

  isUp() {
    return this.status === 'up';
  }
}

// Manages a DYNAMIC set: ONE backend server + the children beside it, keyed by name
// ('box:<id>' — a worker agent, lib/backend/children.js). Shutdown is the reverse of start:
// ALL children (reverse insertion order) THEN the server. Children are added (addChild)
// or removed (removeChild) live, without restarting the set.
class Supervisor extends EventEmitter {
  constructor({ serverSpec, spawnFn = realSpawn }) {
    super();
    this._spawnFn = spawnFn;
    this.server = new Child('backend', serverSpec, spawnFn);
    this._wire(this.server);
    this.children = new Map(); // key -> Child
    this._order = []; // key insertion order, for reverse teardown
    this.stopping = false; // a child added from here on would outlive the stop
  }

  _wire(child) {
    child.on('log', (entry) =>
      this.emit('log', { source: child.name, stream: entry.stream, line: entry.line, ts: entry.ts })
    );
    child.on('status', () => this.emit('status', this.snapshot()));
  }

  // Spawn a child without restarting the set. Idempotent.
  addChild(key, spec) {
    if (this.children.has(key)) return this.children.get(key);
    const child = new Child(String(key), spec, this._spawnFn);
    this._wire(child);
    this.children.set(key, child);
    this._order.push(key);
    child.start();
    return child;
  }

  async removeChild(key, opts) {
    const child = this.children.get(key);
    if (!child) return;
    await child.stop(opts);
    this.children.delete(key);
    // GUARD THE SPLICE. child.stop() awaits a real SIGTERM→exit, so two overlapping
    // removals of the SAME key both pass the `!child` guard above; the loser then finds
    // indexOf === -1, and splice(-1, 1) would evict the LAST entry — some OTHER live
    // child, which keeps running while vanishing from snapshot()/recentLogs()/stop().
    const i = this._order.indexOf(key);
    if (i >= 0) this._order.splice(i, 1);
    this.emit('status', this.snapshot()); // child.stop() doesn't emit on its own
  }

  // Stops a child and keeps it in the set.
  async stopChild(key, opts) {
    const child = this.children.get(key);
    if (!child) return false;
    await child.stop(opts);
    this.emit('status', this.snapshot()); // child.stop() doesn't emit on its own
    return true;
  }

  start() {
    this.stopping = false;
    this.server.start();
    for (const id of this._order) this.children.get(id).start();
  }

  async stop(opts) {
    this.stopping = true;
    for (const id of [...this._order].reverse()) await this.children.get(id).stop(opts);
    await this.server.stop(opts);
  }

  async restart(opts) {
    await this.stop(opts);
    this.start();
  }

  snapshot() {
    const runners = {};
    for (const id of this._order) {
      const c = this.children.get(id);
      runners[id] = { status: c.status, exitCode: c.exitCode, exitSignal: c.exitSignal };
    }
    // The keys are `orchestrator` (the server) and `runners` (the children): the Debug page
    // reads both (apps/frontend StatusStrip, DebugBody). Rename both sides together or not at all.
    return {
      orchestrator: {
        status: this.server.status,
        exitCode: this.server.exitCode,
        exitSignal: this.server.exitSignal,
      },
      runners,
    };
  }

  recentLogs(limit = 200) {
    const tag = (c) =>
      c.logs.map((e) => ({ source: c.name, stream: e.stream, line: e.line, ts: e.ts }));
    let all = tag(this.server);
    for (const id of this._order) all = all.concat(tag(this.children.get(id)));
    return all.slice(-limit);
  }
}

// SIGTERM/SIGINT take the same path as Cmd+Q. Unhandled, they end this process on the spot and
// the children (each its own process) are reparented to PID 1, still listening. Once only: a
// second signal during the teardown must not start another.
function quitOnSignals(quit, proc = process, signals = ['SIGTERM', 'SIGINT']) {
  let fired = false;
  for (const sig of signals) {
    proc.on(sig, () => {
      if (fired) return;
      fired = true;
      quit();
    });
  }
}

module.exports = { Child, Supervisor, RING, quitOnSignals, killTreeWindows };
