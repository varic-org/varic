// Process supervision for the backend server + runners. No Electron — uses
// child_process, with an injectable spawn so the lifecycle/shutdown logic is
// testable under `node --test` with a fake spawn. Electron main wires the real
// child_process.spawn and forwards log lines to the renderer.
const { spawn: realSpawn } = require('child_process');
const { EventEmitter } = require('events');

const RING = 400; // log lines kept in memory per child for the dashboard tail

// Windows has no SIGTERM. `proc.kill()` there is TerminateProcess whatever signal it is
// handed: the one process ends at once, no handler runs in it, and everything IT started — a
// runner's model CLI, the server's Chromium — lives on, because a Windows child does not die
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

// Manages a DYNAMIC set: ONE backend server (serves all projects) + ONE runner
// child per LOCAL project, keyed by integer projectId, + the box agent ('box:<id>').
// Start order: the server THEN every runner (runners need the port up). Shutdown is
// the reverse: ALL runners (reverse insertion order) THEN the server. Runners can be
// added (addRunner) or removed (removeRunner) live, without restarting the set.
class Supervisor extends EventEmitter {
  constructor({ serverSpec, runnerSpecs = [], spawnFn = realSpawn }) {
    super();
    this._spawnFn = spawnFn;
    this.server = new Child('backend', serverSpec, spawnFn);
    this._wire(this.server);
    this.runners = new Map(); // projectId -> Child
    this._order = []; // projectId insertion order, for reverse teardown
    this.stopping = false; // a child added from here on would outlive the stop
    for (const { projectId, spec } of runnerSpecs) this._addRunnerChild(projectId, spec);
  }

  _wire(child) {
    child.on('log', (entry) =>
      this.emit('log', { source: child.name, stream: entry.stream, line: entry.line, ts: entry.ts })
    );
    child.on('status', () => this.emit('status', this.snapshot()));
  }

  _addRunnerChild(projectId, spec) {
    // A numeric id is a per-project runner ('runner:7'); a string key names
    // itself ('box:1' — the box agent, lib/backend/children.js).
    const name = typeof projectId === 'string' ? projectId : `runner:${projectId}`;
    const child = new Child(name, spec, this._spawnFn);
    this._wire(child);
    this.runners.set(projectId, child);
    this._order.push(projectId);
    return child;
  }

  // Spawn a new project's runner without restarting the set. Idempotent.
  addRunner(projectId, spec) {
    if (this.runners.has(projectId)) return this.runners.get(projectId);
    const child = this._addRunnerChild(projectId, spec);
    child.start();
    return child;
  }

  async removeRunner(projectId, opts) {
    const child = this.runners.get(projectId);
    if (!child) return;
    await child.stop(opts);
    this.runners.delete(projectId);
    // GUARD THE SPLICE. child.stop() awaits a real SIGTERM→exit (hundreds of ms for a
    // Python runner), so two overlapping removals of the SAME key both pass the
    // `!child` guard above; the loser then finds indexOf === -1, and splice(-1, 1)
    // would evict the LAST entry — some OTHER project's live runner, which keeps
    // running while vanishing from snapshot()/recentLogs()/stop() (orphaned on quit).
    const i = this._order.indexOf(projectId);
    if (i >= 0) this._order.splice(i, 1);
    this.emit('status', this.snapshot()); // child.stop() doesn't emit on its own
  }

  // Per-project lifecycle for the in-app Runner panel. Operates on the EXISTING
  // Child (kept in the map) so it can re-spawn from its stored spec — distinct
  // from the global start/stop/restart, which also bounce the server. No-op
  // (returns false) when the project has no runner child.
  startRunner(projectId) {
    const child = this.runners.get(projectId);
    if (!child) return false;
    child.start();
    return true;
  }

  async stopRunner(projectId, opts) {
    const child = this.runners.get(projectId);
    if (!child) return false;
    await child.stop(opts);
    this.emit('status', this.snapshot()); // child.stop() doesn't emit on its own
    return true;
  }

  async restartRunner(projectId, opts) {
    const child = this.runners.get(projectId);
    if (!child) return false;
    await child.stop(opts);
    child.start();
    return true;
  }

  start() {
    this.stopping = false;
    this.server.start();
    for (const id of this._order) this.runners.get(id).start();
  }

  async stop(opts) {
    this.stopping = true;
    for (const id of [...this._order].reverse()) await this.runners.get(id).stop(opts);
    await this.server.stop(opts);
  }

  async restart(opts) {
    await this.stop(opts);
    this.start();
  }

  snapshot() {
    const runners = {};
    for (const id of this._order) {
      const c = this.runners.get(id);
      runners[id] = { status: c.status, exitCode: c.exitCode, exitSignal: c.exitSignal };
    }
    // The server's key is still `orchestrator`: the Debug page reads `snapshot.orchestrator`
    // (apps/frontend StatusStrip, DebugBody). Rename both sides together or not at all.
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
    for (const id of this._order) all = all.concat(tag(this.runners.get(id)));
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
