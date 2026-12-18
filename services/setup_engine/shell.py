"""The setup agent's shell, and the wall around it.

Split from `setup_agent.py` for the 500-line ceiling, and the cut is a real boundary: this
module is what varic REFUSES, `setup_agent` is what it does with a model. Every tool here is
gated by `setup_core.classify` before anything runs, and the gate is code rather than a
sentence in a prompt precisely because it has to hold when the model is wrong (R372: the
executor asks before it destroys or installs).

It is shaped as a `SourcesRuntime` -- `tools()`, `call()`, `withdrawn()`, `call_cap` -- so the
Claude harness proxies it with no change to `llm_core`, and its own default-deny PreToolUse
hook still fronts every call.
"""

from __future__ import annotations

import logging
import os
import threading
import time

from setup_core.classify import classify
from setup_core.vocab import ASK, RUN, STOP
from setup_engine import (
    local,
    registry_login,
    runtime_audit,
    script_scan,
    spellings,
    untracked_guard,
)
from setup_engine import shell_checks as checks
from setup_engine.inbox import ASK_TOOL
from setup_engine.local import SCRATCH, LocalMachine
from setup_engine.shell_checks import INTERPRETERS  # noqa: F401 -- its old address
from setup_engine.shell_tools import SHELL_TOOLS
from setup_engine.tracked_guard import Originals, TrackedGuard
from setup_engine.turn_wait import _LetGo, until_cancelled  # noqa: F401 -- their old address

log = logging.getLogger(__name__)

#: How many shell calls may FAIL in one message. A call that succeeds is given back: a big
#: repo's fifty clean installs and checks are progress, not a runaway (`budget.STALL_S` is).
CALL_CAP = 60
#: How many shell calls one whole conversation may make, across every message in it.
SESSION_CAP = 400
#: A single foreground command's hard cap. The working limit is silence (`local.IDLE_S`): a
#: command still printing runs on, one that stops printing is stopped. Background services
#: are not bounded by either -- they are stopped at the end.
COMMAND_TIMEOUT_S = 3600.0
#: Lines of a probe's output kept: its whole output is read as data, not as a failure's tail.
_PROBE_LINES = 5000


#: The env a command sees. NOT the person's environment: that carries every key they have ever
#: exported. What a dev server needs to start is on this list; what it needs beyond it is a
#: variable the runbook must name.
#: Kept as the name the older callers import. The list itself moved to `LocalMachine`, which
#: is the only plane it is true of.
def _env() -> dict:
    return {k: os.environ[k] for k in LocalMachine.PASSTHROUGH if k in os.environ}


def _tail(text: str, n: int = 4000) -> str:
    return text[-n:] if len(text) > n else text


def _last_line(text: str) -> str:
    return next((ln.strip() for ln in reversed(text.splitlines()) if ln.strip()), '')


class SetupShell:
    """The agent's shell, as a `sources`-shaped runtime the harness proxies.

    Three tools. `run` is the shell; every call is classified before it executes. `service_log`
    reads what a background process has printed so far. `stop_service` ends one. The harness's
    own default-deny hook still fronts all three, and `withdrawn` answers it.
    """

    #: The turn's whole tool surface (`stdio_proxy.owns_its_tools`): a vendor CLI's own shell is off.
    owns_its_tools = True
    call_cap = CALL_CAP

    session_cap = SESSION_CAP

    #: The person said to finish (`prose.wants_finish`): every tool is withdrawn until the
    #: conversation's next message, so the reply can only be the result.
    finish_now = False

    #: This message's limits and failure reader (`budget.Budget`), or None for none.
    budget = None
    #: A plane's own refusal before a command is classified (`argv -> reason or ''`).
    guard = None

    def __init__(
        self,
        root=None,
        *,
        machine=None,
        consent=None,
        on_event=None,
        env=None,
        cancel=None,
        inbox=None,
        extras=None,
        redact=None,
    ):
        # `machine` is WHERE commands land (a laptop worktree, or a cage). `root` alone still
        # works and means "local", which keeps every existing caller and test unchanged.
        if machine is None:
            machine = LocalMachine(root or '', env=env, cancel=cancel)
        elif env:
            # A machine is built before its env is known, and the argument was silently
            # dropped whenever one was supplied -- so on the cloud plane the project's own
            # secrets reached not a single command. Merge, never replace: the machine may
            # carry its own.
            machine.env = {**getattr(machine, 'env', {}), **env}
        self.machine = machine
        self.root = self.machine.root
        #: The version managers this laptop had before setup began (`runtime_audit`).
        self.had = runtime_audit.existing(machine)
        self._consent = consent
        # Set when the person closed the page. Checked before every dispatch: a command is
        # the unit of work here, so between two of them is the honest place to stop.
        self._cancel = cancel
        self._emit = on_event or (lambda ev: None)
        self._services: dict = {}
        #: Every file `write_file` wrote this run, resolved -- see `script_scan`.
        self._written: set = set()
        #: When this shell opened: a file OUTSIDE the project that changed after it arrived
        #: during this setup (inside, `_originals` decides). Backdated 2s because filesystem
        #: times can be coarser than the clock (CI's box missed a script written in the
        #: shell's first second). Erring early only means a file edited just before setup
        #: gets scanned too.
        self.started = time.time() - 2.0
        self._calls = 0
        self._total = 0
        #: `(command, monotonic start)` of the foreground command running now, else None, and
        #: when this message began: what the live status reads (`live.snapshot`).
        self.current = None
        self.began = time.monotonic()
        #: The person's side of the conversation (`inbox.Inbox`), or None when nobody is there.
        self._inbox = inbox
        #: Tools run in THIS process, not on the machine: `{name: (schema, handler(args))}` --
        #: `read_url`, `save_secret`. Counted against the caps like any shell call.
        self._extras = dict(extras or {})
        #: What every tool result passes through before the model reads it (secret masking).
        self._redact = redact or (lambda text: text)
        self._lock = threading.Lock()
        self.log: list = []
        #: `(position in log, name)` of every service the agent stopped itself.
        self.stopped: list = []
        self._closed = False
        #: Where a local run's probes write (`classify`'s `scratch`): never /tmp.
        self._scratch = SCRATCH if isinstance(machine, LocalMachine) else ''
        if self._scratch:
            os.makedirs(os.path.join(self.root, SCRATCH), exist_ok=True)
        # Snapshotted now, before any command: the host path the tracked files live at.
        host = getattr(machine, 'checkout', None)
        host = host or (self.root if isinstance(machine, LocalMachine) else '')
        own = getattr(machine, 'tracked_guard', None)  # a VM answers from inside (`vm.VmGuard`)
        self._guard = own() if callable(own) else TrackedGuard(host)
        #: The files the project had before any command, and where this run put files by
        #: name since: whose code a script is (`script_scan._authored`).
        self._originals = Originals(host, self._guard)
        self._ignored = untracked_guard.snapshot_ignores(host, self._guard)
        self._placed: set = set()
        #: What a build command here named as its output (`script_scan.built`).
        self._built: set = set()

    # -- the sources interface --------------------------------------------------------------
    def tools(self) -> list:
        if self._closed or self.capped():
            return []
        extras = [schema for schema, _ in self._extras.values()]
        return ([ASK_TOOL] if self._inbox is not None else []) + extras + list(SHELL_TOOLS)

    def _stopped(self) -> bool:
        return self._cancel is not None and self._cancel.is_set()

    def capped(self) -> str:
        return checks.capped(self)

    #: Where the current message's commands start in `log`.
    mark = 0

    def begin_message(self) -> None:
        """A new message from the person: a fresh per-message budget, the session one kept."""
        with self._lock:
            self._calls = 0
            self.mark = len(self.log)
            self.began = time.monotonic()

    def uncount(self, total: bool = True) -> None:
        """Give one shell call back to this message: a failure that was the machine's
        (`Budget.credit`), or with `total=False` a wait or a look, which the conversation's
        own limit still counts."""
        with self._lock:
            self._calls = max(0, self._calls - 1)
            if total:
                self._total = max(0, self._total - 1)

    def withdrawn(self, name: str) -> str:  # noqa: ARG002 -- one cap for all three
        if self._stopped():
            # The cancel checkpoint the runner consults before it dispatches anything. Said
            # to the MODEL, so it winds up and writes what it has instead of retrying.
            # NOT "closed the page": a closed page leaves the run going now, and this flag is
            # set by one thing only -- a press on Stop.
            return 'Shell tools are withdrawn: Stop was pressed, so this run stops here.'
        if self.budget is not None and self.budget.over():
            return self.budget.nudge()
        if self.finish_now:
            return (
                'Shell tools are withdrawn: you were told to finish. Do it now -- reply '
                'with the runbook and the setup-result block, using what they said.'
            )
        reason = self.capped()
        return f'Shell tools are withdrawn: this run {reason}.' if reason else ''

    def call(self, name: str, args: dict) -> tuple[str, bool]:
        # Checked here as well as in `withdrawn`: that hook belongs to one runner's
        # permission callback, and this is the door every caller comes through.
        if self._stopped():
            return self.withdrawn(name), True
        if self.finish_now:
            # The message that said so rides back with the refusal, so the agent reads it.
            said = self._inbox.drain() if self._inbox is not None else ''
            return self.withdrawn(name) + said, True
        if name == 'ask_user' and self._inbox is not None:
            capped = self.budget.ask() if self.budget is not None else ''
            return (capped, True) if capped else self._inbox.ask_tool(args or {})
        if self.budget is not None and self.budget.over():
            self.finish_now = True
            return self.withdrawn(name), True
        with self._lock:
            if self.capped():
                return self.withdrawn(name), True
            self._calls += 1
            self._total += 1
        text, is_error = self._dispatch(name, args)
        if not is_error:
            self.uncount(total=False)  # only failures spend this message's calls
        self.current = None
        text = self._redact(text)
        # Whatever the person typed since the last call rides back with this result, so the
        # agent reads it before its next step rather than after the whole turn.
        return (text + self._inbox.drain() if self._inbox is not None else text), is_error

    def _dispatch(self, name: str, args: dict) -> tuple[str, bool]:
        try:
            if name in self._extras:
                return self._extras[name][1](args or {})
            if name == 'run':
                return self._run(args or {})
            if name == 'service_log':
                return self._service_log(args or {})
            if name == 'stop_service':
                return self._stop_service(args or {})
            if name == 'write_file':
                return self._write_file(args or {})
        except ValueError as exc:
            # A refusal the runtime made on purpose (a path outside the folder). A sentence
            # for the model, not a traceback for the log.
            return f'varic refused this: {exc}', True
        except Exception as exc:  # noqa: BLE001 -- the model must see a sentence, not a crash
            log.exception('setup shell: %s failed', name)
            return f'{name} failed inside varic: {exc}', True
        return f'unknown tool {name}', True

    # -- the tools --------------------------------------------------------------------------
    def _cwd(self, rel: str) -> str:
        try:
            return self.machine.resolve(rel)
        except ValueError as exc:
            raise ValueError(f'cwd {exc}') from None

    def _run(self, args: dict) -> tuple[str, bool]:
        argv = [str(a) for a in (args.get('argv') or [])]
        bad = checks.malformed(self, argv)
        if bad:
            return bad, True
        extra = args.get('env') or {}
        if not isinstance(extra, dict):
            return 'env must be an object of NAME: value', True
        if extra:
            # `env K=V cmd` is what runs and what is recorded: a replay sets the same variable.
            argv = ['env', *(f'{k}={v}' for k, v in extra.items()), *argv]
        own = getattr(self.machine, 'env', {}).get('COMPOSE_PROJECT_NAME', '')
        argv = checks.own_project(argv, own)
        cwd = self._cwd(str(args.get('cwd') or ''))
        spent = checks.before(self, argv)
        if spent:
            self.log.append({'argv': argv, 'cwd': self.machine.display(cwd), 'refused': spent})
            self._refused(argv, spent)
            return spent, True
        disposable = getattr(self.machine, 'disposable', False)
        guarded, installs = (getattr(self.machine, k, False) for k in ('guarded', 'installs'))
        verdict, reason = classify(
            argv, repo_root=self.root, disposable=disposable, guarded=guarded, scratch=self._scratch,
            cwd=os.path.normpath(os.path.join(self.root, self.machine.display(cwd))), installs=installs,
        )  # fmt: skip
        verdict, reason = checks.gate(self, argv, verdict, reason, STOP, ASK)
        # A script this run authored is read first (`script_scan`) -- on a laptop, and in a
        # cage with no egress guard. A guarded cage runs `node -e` too. Read on EVERY road
        # that can end in it running: an ASK that Auto would allow is such a road.
        read = (
            script_scan.scan(self, argv, cwd)
            if verdict != STOP and (not disposable or not guarded)
            else None
        )
        if read and read[1]:
            verdict = ASK
            reason = f'{read[0]} was written during this setup, and varic will not run it unasked'
            if self._inbox is not None:
                # Every time, Auto too, and on a card naming the line (`Inbox.consent`).
                self._inbox.sticky[' '.join(argv)] = (script_scan.question(*read), 'no')
        entry = {'argv': argv, 'cwd': self.machine.display(cwd), 'verdict': verdict}
        allowed = False
        if verdict == ASK:
            allowed = self._consent(argv, verdict, reason) if self._consent else False
            if allowed is None:
                # Asked, and the card is still open: the answer arrives as a later message.
                # It did not run, and nobody refused it: the card is its row on the page.
                entry['waiting'] = reason
                self.log.append(entry)
                return spellings.on_hold(self._inbox, argv, reason), True
            if not allowed:
                entry['refused'] = reason
                self.log.append(entry)
                self._refused(argv, reason)
                return (
                    f'varic will not run this without a yes, and there is none: '
                    f'{reason}. Do not reach the same end another way (a script, a different '
                    'interpreter): carry on without it, or stop and say what you need.',
                    True,
                )
        elif verdict != RUN:
            entry['refused'] = reason
            self.log.append(entry)
            self._refused(argv, reason)
            return f'varic refused this and will not ask: {reason}', True

        script_scan.placed(self, argv, cwd)
        login = registry_login.before(self, argv)
        self._emit({'event': 'step_started', 'id': self._step_id(argv), 'argv': argv})
        if args.get('background'):
            name = str(args.get('name') or f'service{len(self._services) + 1}')
            # What had already died when this started: a restart of one of them (`verdict`).
            dead = [s.pid for s in self._services.values() if not s.alive()]
            started = self.machine.start(argv, cwd=cwd)
            self._services[name] = started
            time.sleep(2.0)  # let it print its first lines, so the reply is not empty
            entry.update({'background': name, 'pid': started.pid, 'after': dead})
            self.log.append(entry)
            if self.budget is not None:
                self.budget.progress(argv)
            told, why = checks.drift(self._guard, entry, allowed is True)
            self._emit({'event': 'step_finished', 'id': self._step_id(argv), 'state': 'ok', **why})
            return (
                f'started as service {name!r} (pid {started.pid}). Output so far:\n'
                f'{_tail(started.output(), 2500)}\n'
                f'(read more with service_log name={name!r}){login}{told}',
                False,
            )
        timeout = float(args.get('timeout_s') or COMMAND_TIMEOUT_S)
        self.current = (self._step_id(argv), time.monotonic())
        result = self.machine.run(argv, cwd=cwd, timeout_s=timeout)
        exit_code = result.get('exit_code')
        entry.update({'exit_code': exit_code, 'seconds': round(result.get('duration_s') or 0, 1)})
        self.log.append(entry)
        state = 'ok' if exit_code == 0 else 'stopped' if self._stopped() else 'failed'
        # One line per command, so a sent log says what setup ran and how the failure read.
        said = '' if state == 'ok' else self._redact(_last_line(result.get('output') or ''))
        log.info(
            'setup ran `%s` -> exit %s in %ss%s',
            self._step_id(argv),
            exit_code,
            entry['seconds'],
            f': {said[:300]}' if said else '',
        )
        told, why = checks.drift(self._guard, entry, allowed is True)
        code = {} if state != 'failed' or result.get('timed_out') else {'exit_code': exit_code}
        more, seen = checks.after(self, argv, result, cwd)
        self._emit(
            {'event': 'step_finished', 'id': self._step_id(argv), 'state': state}
            | why
            | code
            | seen
        )
        head = f'exit {exit_code}'
        if result.get('start_error'):
            head = 'could not start'
        elif result.get('stalled') == 'input':
            head = (
                'STOPPED: it was waiting for someone to type an answer, and nothing can here. '
                'Give it non-interactively -- an environment variable (`PGPASSWORD`), a flag '
                '(`-w`, `--yes`, `--no-input`) -- or ask the person'
            )
        elif result.get('stalled') == 'idle':
            head = f'STOPPED: it printed nothing for {local.IDLE_S:.0f}s (exit {exit_code})'
        elif result.get('timed_out'):
            head = f'TIMED OUT after {timeout:.0f}s (exit {exit_code})'
        oom = checks.out_of_memory(self.machine, exit_code, argv)
        return (
            f'{head}\n{_tail(result.get("output") or "")}{login}{told}{more}{oom}',
            exit_code != 0,
        )

    def _probe(self, argv: list, cwd: str = '') -> str:
        """A read-only command Varic chose (`budget`), on the machine the step ran on, in
        the folder it ran in when that matters (a compose file is read from there)."""
        # A probe's output is read whole (a compose config is hundreds of lines), so a machine
        # that can keep more than a failure's tail is asked to.
        where = {'cwd': cwd or self.root, 'timeout_s': 20}
        try:
            try:
                run = self.machine.run(argv, keep=_PROBE_LINES, **where)
            except TypeError:
                run = self.machine.run(argv, **where)
            return run.get('output') or ''
        except Exception:  # noqa: BLE001 -- a probe that cannot run says nothing
            return ''

    def _step_id(self, argv: list) -> str:
        # Masked BEFORE the cut: an 80-char cut through a secret leaves a tail no mask matches.
        return self._redact(' '.join(argv))[:80]

    def _refused(self, argv: list, reason: str) -> None:
        # Its own id, the command's: without one every refusal upserted into ONE row.
        self._emit(
            {'event': 'step_refused', 'id': self._step_id(argv), 'argv': argv, 'why': reason}
        )

    def answered(self, command: str, yes: bool) -> None:
        """A card that outlived its tool call was answered: the command that waited on it is
        refused, or granted and still to be run -- one state, never both."""
        for entry in self.log:
            if 'waiting' in entry and ' '.join(entry['argv']) == command:
                entry['granted' if yes else 'refused'] = entry.pop('waiting')
                if not yes:
                    self._refused(entry['argv'], entry['refused'])

    def _service_log(self, args: dict) -> tuple[str, bool]:
        started = self._services.get(str(args.get('name') or ''))
        if started is None:
            return f'no service named {args.get("name")!r}; running: {sorted(self._services)}', True
        alive = 'alive' if started.alive() else f'EXITED (code {started.exit_code()})'
        oom = '' if started.alive() else checks.out_of_memory(self.machine, started.exit_code())
        return f'{alive}\n{_tail(started.output())}{oom}', False

    def _write_file(self, args: dict) -> tuple[str, bool]:
        # Recorded as the workspace-relative path: the workspace is thrown away, the record is not.
        rel = self.machine.display(self._cwd(str(args.get('path') or '')))
        if self.machine.isdir(rel):
            return f'{rel} is a directory', True
        tracked = self.machine.tracked(rel)
        refused = (
            f'varic will not write {rel}: the repository tracks it, and setup never edits source '
            'to get past an error. Say what is wrong with it instead.'
            if tracked
            else untracked_guard.refuse_write(rel, self._originals.root, self._originals)
        )
        if refused:
            # A row the person sees too (F8), not only the agent's tool result.
            self.log.append({'write': rel, 'refused': 'tracked by the repository' if tracked
                             else 'a new code file'})  # fmt: skip
            self._emit({'event': 'step_refused', 'id': f'write {rel}', 'why': refused})
            return refused, True
        content = str(args.get('content') or '')
        self.machine.write(rel, content)
        self._written.add(self.machine.resolve(rel))
        self.log.append({'write': rel, 'bytes': len(content)})
        self._emit({'event': 'step_finished', 'id': f'write {rel}', 'state': 'ok'})
        return f'wrote {len(content)} bytes to {rel}', False

    def _stop_service(self, args: dict) -> tuple[str, bool]:
        started = self._services.pop(str(args.get('name') or ''), None)
        if started is None:
            return f'no service named {args.get("name")!r}', True
        started.stop()
        # Not in `log`: that is the command record a replay runs.
        self.stopped.append((len(self.log), str(args.get('name') or '')))
        return 'stopped', False

    def recorded(self) -> list:
        """The command log, each background start marked `ended` when its server was stopped or
        died by now: only the servers still up are how the project runs."""
        live = {s.pid for s in self._services.values() if s.alive()}
        return [
            {**e, 'ended': e['pid'] not in live} if e.get('background') else e for e in self.log
        ]

    def close(self) -> None:
        self._closed = True
        for started in self._services.values():
            try:
                started.stop()
            except Exception:  # noqa: BLE001
                pass
        self._services.clear()
        self.machine.close()
