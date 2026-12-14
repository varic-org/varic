"""How long setup may keep trying, and what it says when it stops (R439 §3-§5).

Limits, all said out loud when hit: a step may fail `ATTEMPTS_PER_STEP` times for the same
reason; one message's work may go `STALL_S` of WORKING time with no new step succeeding, and
may take `RUN_BUDGET_S` of it at most, progress or not -- the time spent waiting on the person
does not count, and neither does the time a command itself takes to run (a build, a
migration), up to `COMMAND_CREDIT_S`. The shell's own call limits (`shell.CALL_CAP`) stop
here too (`cap`). Past any, the shell refuses and the agent is told to finish; the stop report
is Varic's, built from the log, not the agent's words, and ends on the one thing to do next.

It also reads every failed command (`setup_core.diagnose`) so the agent gets the cause in one
line, and waits for Docker after it starts it, so nobody is told to start Docker themselves.
Split from `shell.py`, which only calls `before` and `after`.
"""

from __future__ import annotations

import os
import re
import threading
import time

from setup_core.container_argv import parse
from setup_core.diagnose import PROBES, diagnose

#: The same step failing for the same cause: a repeat, not progress.
ATTEMPTS_PER_STEP = 3
#: One step failing at all, whatever the causes: the limit every step has (R439 §4).
TRIES_PER_STEP = 8
#: Questions (`ask_user`) one message from the person may put to them.
ASKS_PER_MESSAGE = 5
#: The hard ceiling on one message's working time, however well it is going.
RUN_BUDGET_S = 60 * 60
#: Working time with no new step succeeding: a big repo making progress keeps going, an
#: agent going round in circles stops here.
STALL_S = 20 * 60
#: What the person does after a stop that nothing failing caused: the work is kept.
CARRY_ON = 'Send "continue" in this chat: setup picks up from here, and what is done stays done.'
#: Varic's own correction turns after a failed verdict, per message from the person (the card
#: answers and notes that continue it share the count), by autonomy.
MAX_CORRECTIONS = {'manual': 2, 'auto': 4}
#: How much setup asks (R439): Manual asks first, Auto runs machine-level steps unasked.
AUTONOMY = ('auto', 'manual')
#: How long a started Docker may take to answer `docker info`.
DOCKER_WAIT_S = 120.0

#: The time a command itself takes is the project's, not the agent's: a cold image build and
#: two hundred migrations are longer than `RUN_BUDGET_S` on their own, and stopping there read
#: as a failure. It is given back, up to this much a message -- so a message still ends, at
#: `RUN_BUDGET_S + COMMAND_CREDIT_S` at the latest. `sleep` is the agent choosing to wait,
#: not a command's own work, and counts.
COMMAND_CREDIT_S = 40 * 60
#: Failures that are the machine's, not the project's: something else on it holds a port or
#: a container name. Their shell call is given back, up to this many, so a crowded laptop
#: does not spend the message before the app itself is reached.
MACHINE_CLASHES = frozenset({'port_in_use', 'container_name_taken'})
CLASH_CREDIT_CALLS = 10

BUDGET_NUDGE = (
    'Varic stopped you: {why}. Your shell is withdrawn. Reply now with the runbook, then the '
    'setup-result block -- `blocked_by` names the one thing they must do next.'
)

#: Programs whose failures are probes of what setup itself started, not steps: a curl before
#: the server is up fails, and that is not an attempt at anything.
_PROBING = frozenset({'curl', 'wget', 'pg_isready', 'lsof', 'which'})


#: Container verbs that act on ONE named thing: it is part of the step's name.
_ON_ONE = frozenset({'run', 'exec', 'start', 'stop'})


def _step(argv: list) -> tuple:
    """A step's name: the program and its first two words, wrappers (`env X=1`) skipped. A
    container command is its program and verb, whatever `-f` / `--profile` it carries -- a
    flag's value is not a different step -- and, for a verb that acts on one image or
    container (`run`, `exec`, `start`, `stop`), that one too."""
    tokens = [str(a) for a in argv]
    while tokens and (os.path.basename(tokens[0]) == 'env' or '=' in tokens[0]):
        tokens = tokens[1:]
    program = os.path.basename(tokens[0]) if tokens else ''
    read = parse(tokens) if tokens else None
    if read:
        verb = read['verb']
        after = tokens[tokens.index(verb) + 1 :]
        one = read['target'] or next((t for t in after if not t.startswith('-')), '')
        return (
            program,
            *(['compose'] if read['compose'] and program != 'docker-compose' else []),
            verb,
            *([one] if verb in _ON_ONE and one else []),
        )
    words = [t for t in tokens[1:] if not t.startswith('-')][:2]
    return (program, *words)


def _probing(argv: list) -> bool:
    step = _step(argv)
    return step[0] in _PROBING or step[:2] == ('docker', 'info')


#: Lines that say nothing about why a command failed: pip's notices, progress bars and counters.
_NOISE = re.compile(
    r'^(?:\[notice\]|notice:|note:|hint:|npm notice|npm warn|warning:|.*[━█]{3,}'
    r'|\s*[#=.>|\-\s]*\d+(?:\.\d+)?\s*%|\s*(?:Downloading|Collecting|Building wheel|Installing|Preparing|Using cached|Resolving|'
    r'Requirement already)\b|[\s━─#=>.|-]*$)',
    re.I,
)
_ERROR = re.compile(
    r'\b(?:\w*Error|\w*Exception|error|traceback|fatal|failed|cannot|could not|not found)\b', re.I
)


def failure_line(output: str) -> str:
    """The line that says why: the last error or exception line, else the last line that is not
    a notice or progress, else the last line."""
    lines = [ln.strip() for ln in (output or '').splitlines() if ln.strip()]
    said = [ln for ln in lines if not _NOISE.match(ln)]
    fallback = said[-1] if said else lines[-1] if lines else ''
    return next((ln for ln in reversed(said) if _ERROR.search(ln)), fallback)


class Budget:
    """One message's limits. `hold()`/`resume()` bracket time spent waiting on the person."""

    def __init__(
        self,
        *,
        run_s: float = RUN_BUDGET_S,
        stall_s: float = STALL_S,
        attempts: int = ATTEMPTS_PER_STEP,
        tries: int = TRIES_PER_STEP,
        clock=time.monotonic,
        docker_wait_s: float = DOCKER_WAIT_S,
        sleep=time.sleep,
        cancel=None,
        project: str = '',
        sandboxed: bool = False,
    ):
        self.run_s = run_s
        self.stall_s = stall_s
        #: Working time at the last new step that succeeded (`progress`).
        self._progress_at = 0.0
        #: Steps that have succeeded in this message: running one again is not progress.
        self._succeeded: set = set()
        #: The shell's own call limit, as it said it (`cap`).
        self.capped = ''
        self.attempts = attempts
        self.tries = tries
        self.docker_wait_s = docker_wait_s
        self._clock = clock
        self._sleep = sleep
        #: The run's Stop: it lets go of the wait for Docker at once.
        self._cancel = cancel
        #: This project's compose name: a port its own old container holds is said so.
        self.project = project
        #: Commands run inside the laptop's OS sandbox: a refused write is said as one.
        self.sandboxed = sandboxed
        self._asks = 0
        #: A `blocked_by` nothing forced was sent back once already (`turns`).
        self.challenged = False
        #: Varic's correction turns spent (`MAX_CORRECTIONS`), over every turn of this message.
        self.corrections = 0
        self._lock = threading.Lock()
        self._worked = 0.0
        #: Command time (`ran`) and machine clashes' calls (`credit`) given back so far.
        self._credit_s = 0.0
        self._credit_calls = 0
        self._since: float | None = clock()
        #: `{step: [(reason class, line), ...]}`: every failed attempt, in order.
        self.failures: dict = {}
        #: Steps that failed and have since run clean: not what a stop is about.
        self.passed: set = set()
        #: The step Varic will not run again, and why, once one is spent.
        self.exhausted: dict = {}
        #: Why the run stopped ('' while it has not): `attempts` (one cause, repeated),
        #: `tries` (one step, too many times), `time` (the ceiling), `stall` (no progress),
        #: `calls` (failed shell calls) or `session` (the conversation's shell calls).
        self.stopped = ''

    # -- working time ------------------------------------------------------------------------
    def hold(self) -> None:
        with self._lock:
            if self._since is not None:
                self._worked += self._clock() - self._since
                self._since = None

    def resume(self) -> None:
        with self._lock:
            if self._since is None:
                self._since = self._clock()

    def spent(self) -> float:
        with self._lock:
            now = self._clock() - self._since if self._since is not None else 0.0
            return self._worked + now

    def over(self) -> bool:
        """A limit was hit: the shell is withdrawn and the agent told to finish."""
        if not self.stopped:
            spent = self.spent()
            if spent >= self.run_s:
                self.stopped = 'time'
            elif spent - self._progress_at >= self.stall_s:
                self.stopped = 'stall'
        return bool(self.stopped)

    def progress(self, argv: list) -> None:
        """A step succeeded: new, or one that was failing. The stall clock starts again."""
        step = _step(argv)
        if _probing(argv) or (step in self._succeeded and step in self.passed):
            return
        self._succeeded.add(step)
        with self._lock:
            self._progress_at = self._worked + (
                self._clock() - self._since if self._since is not None else 0.0
            )

    def cap(self, kind: str, said: str) -> None:
        """The shell's own call limit was reached (`calls` or `session`): a stop like any."""
        if not self.stopped:
            self.stopped, self.capped = kind, said

    def ran(self, argv: list, seconds: float) -> None:
        """A foreground command finished: the time it took itself is not working time."""
        if not argv or os.path.basename(str(argv[0])) == 'sleep':
            return
        with self._lock:
            give = max(0.0, min(float(seconds or 0), COMMAND_CREDIT_S - self._credit_s))
            self._credit_s += give
            self._worked -= give

    def credit(self, diag: dict | None) -> bool:
        """True when a machine clash's shell call is given back. Nothing once the allowance
        is spent: a clash that never ends still stops."""
        if not diag or diag.get('cls') not in MACHINE_CLASHES:
            return False
        with self._lock:
            if self._credit_calls >= CLASH_CREDIT_CALLS:
                return False
            self._credit_calls += 1
            return True

    def nudge(self) -> str:
        if self.stopped == 'time':
            why = f'this message has used its {round(self.run_s / 60)}-minute limit'
        elif self.stopped == 'stall':
            why = f'no new step has succeeded in {round(self.stall_s / 60)} minutes of work'
        elif self.stopped in ('calls', 'session'):
            why = f'this run {self.capped}'
        elif self.stopped == 'tries':
            why = f'one step failed {self.tries} times in this message'
        else:
            why = f'one step failed {self.attempts} times the same way in this message'
        return BUDGET_NUDGE.format(why=why)

    def ask(self) -> str:
        """Count a question put to the person; why it is not put, once past the cap."""
        self._asks += 1
        if self._asks <= ASKS_PER_MESSAGE:
            return ''
        return (
            f'Not asked: this message has put {ASKS_PER_MESSAGE} questions to them already. '
            'Decide it yourself from the repository, or finish and say what you need.'
        )

    # -- attempts ----------------------------------------------------------------------------
    def before(self, argv: list) -> str:
        """Why Varic will not run this step again, or ''."""
        spent = self.exhausted.get(_step(argv))
        if not spent:
            return ''
        return (
            f'varic will not run this again: `{" ".join(_step(argv))}` failed '
            f'{len(self.failures[_step(argv)])} times ({spent}). Stop and reply with the '
            'runbook and the setup-result block, '
            '`blocked_by` naming the one thing they must do.'
        )

    def after(self, argv: list, exit_code, output: str, probe, own=()) -> tuple[str, dict]:
        """`(text for the agent, fields for the step row)` once a command has run."""
        if exit_code == 0:
            # It works now: what it failed on earlier is behind it (`report`).
            self.progress(argv)
            self.passed.add(_step(argv))
            return self._started_docker(argv, probe), {}
        self.passed.discard(_step(argv))
        diag = diagnose(
            argv, exit_code, output, _only_probes(probe), self.project, self.sandboxed, own
        )
        text = ''
        if diag:
            text = f'\n\nDIAGNOSIS: {diag["message"]}' + (
                f' Next: {diag["action"]}.' if diag.get('action') else ''
            )
        if _probing(argv) or '--version' in argv:
            # Asking what is installed is not an attempt at anything.
            return text, {'diagnosis': diag} if diag else {}
        step = _step(argv)
        last = failure_line(output)
        # The cause, not the class: a second port taken after the first was freed is progress.
        cause = (
            diag.get('key') or diag['cls']
            if diag
            else f'exit {exit_code}: ' + re.sub(r'\d+', '#', last[:160])
        )
        why = diag['message'] if diag else last[:160]
        line = f'`{" ".join(argv)}` -> exit {exit_code}' + (f': {why}' if why else '')
        tries = self.failures.setdefault(step, [])
        tries.append((cause, line, diag))
        same = [t for t in tries if t[0] == cause]
        if len(same) >= self.attempts:
            self.exhausted[step] = diag['message'] if diag else f'exit {exit_code} each time'
            self.stopped = self.stopped or 'attempts'
            text += (
                f'\n\nvaric will not run this again: {self.attempts} attempts failed the same way:\n'
                + '\n'.join(f'- {t[1]}' for t in same)
                + '\nStop and reply with the runbook and the setup-result block.'
            )
        elif len(tries) >= self.tries:
            self.exhausted[step] = 'a different failure each time'
            self.stopped = self.stopped or 'tries'
            text += (
                f'\n\nvaric will not run this again: it failed {self.tries} times in this message:\n'
                + '\n'.join(f'- {t[1]}' for t in tries)
                + '\nStop and reply with the runbook and the setup-result block.'
            )
        return text, {'diagnosis': diag} if diag else {}

    def _started_docker(self, argv: list, probe) -> str:
        """After `open -a Docker`: wait for the daemon, so the next command finds it up."""
        tokens = [str(a) for a in argv]
        if os.path.basename(tokens[0]) != 'open' or 'docker' not in (t.lower() for t in tokens):
            return ''
        end = self._clock() + self.docker_wait_s
        waited = 0.0
        while True:
            if 'Server Version' in (probe(['docker', 'info']) or ''):
                return f'\n\nDocker is up (docker info answered after {waited:.0f}s).'
            if self._clock() >= end:
                return f'\n\nDocker did not answer `docker info` within {self.docker_wait_s:.0f}s.'
            if self._cancel is not None:
                if self._cancel.wait(3.0):
                    return '\n\nStop was pressed: varic stopped waiting for Docker.'
            else:
                self._sleep(3.0)
            waited += 3.0

    # -- the stop ------------------------------------------------------------------------------
    def report(self) -> dict | None:
        """What failed, what was tried (one line each), and the one thing the person must do --
        Varic's, from what it ran. None while neither limit was hit."""
        if not self.stopped:
            return None
        # Only what was still failing when it stopped: a clash it fixed twenty minutes ago is
        # not why it stopped, and naming it sent people to fix what was already fixed.
        open_ = [tries for step, tries in self.failures.items() if step not in self.passed]
        tried = [line for tries in open_ for _cls, line, _d in tries]
        last = next((t for tries in reversed(open_) for t in reversed(tries)), None)
        diag = last[2] if last else None
        if self.stopped == 'time':
            why = f"Setup stopped at this message's {round(self.run_s / 60)}-minute limit."
        elif self.stopped == 'stall':
            why = (
                f'Setup stopped: no new step succeeded in {round(self.stall_s / 60)} minutes '
                'of work.'
            )
        elif self.stopped == 'calls':
            why = f'Setup stopped: this message {self.capped}.'
        elif self.stopped == 'session':
            why = f'Setup stopped: this conversation {self.capped}.'
        elif self.stopped == 'tries':
            why = f'Setup stopped: one step failed {self.tries} times in this message.'
        else:
            why = f'Setup stopped: one step failed {self.attempts} times the same way in this message.'
        failed = (
            f'`{" ".join(next(iter(self.exhausted)))}`: {next(iter(self.exhausted.values()))}'
            if self.exhausted
            # Nothing failing: `why` says it all, and `you_do` is to carry on.
            else (last[1] if last else '')
        )
        you_do = (
            'Press "Set up again" to start a fresh setup: this conversation has no shell '
            'calls left.'
            if self.stopped == 'session'
            else diag['action'][0].upper() + diag['action'][1:] + '.'
            if diag and diag.get('action')
            else 'Read what failed above, fix it, and send a message to try again.'
            if last or self.exhausted
            else CARRY_ON
        )
        step = ' '.join(next(iter(self.exhausted))) if self.exhausted else ''
        return {
            'why': why,
            'failed': failed,
            'tried': tried,
            'you_do': you_do,
            'step': step,
            # Of the step it stopped on: every failure of the message read as "7 tries on
            # docker compose up" over a limit of three.
            'tries': len(self.failures[next(iter(self.exhausted))])
            if self.exhausted
            else len(tried),
            'minutes': max(1, round(self.spent() / 60)),
        }


def _only_probes(probe):
    """The probe, refusing anything but `diagnose.PROBES`."""

    def run(argv):
        if any(tuple(argv[: len(p)]) == p for p in PROBES):
            return probe(argv)
        return ''

    return run
