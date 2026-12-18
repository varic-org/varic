"""Setup as a conversation: one live agent session per run, the person talking whenever.

The one-shot capture took one model turn (plus one correction) and ended, so a note typed
mid-run killed the run and started it again from the top. Here the run is a session
(`llm_core.harnesses.claude.session`): every message -- the first instruction, a note typed
while it works, the answer to a question it asked -- lands in the SAME conversation, with
everything the agent already read and ran still in context.

What stays Varic's is unchanged: every command goes through the classifier (R372), and
"working" is Varic's verdict on the agent's proposed end check, taken per setup-result block
(R370). A verified result that asked nothing rests at once (`turns.linger`); any other turn
waits `IDLE_S` for the person. Resting -- services stopped, workspace and session torn down,
the transcript kept -- and a later message resumes a NEW conversation seeded with `digest()`.

States: `working`, `waiting_for_you` (the turn ended on a question the person has to answer),
`done` (the turn ended asking nothing, whatever the verdict; session still open), `paused`,
`stopped`.
"""

from __future__ import annotations

import logging
import os
import threading
import time

from setup_core import dbdetect
from setup_core.container_argv import compose_project_name
from setup_core.redact import Redactor
from setup_core.runtimes import RuntimeStop
from setup_engine import agent as setup_agent
from setup_engine import deploy_turn, frontends, image_turn, runtime_turn, turns, verdict, web
from setup_engine.agent_prompt import task_prompt
from setup_engine.budget import AUTONOMY
from setup_engine.digest import digest as digest_of
from setup_engine.inbox import ASK_HOLD_S, Inbox
from setup_engine.llm import NO_MODEL, PlannerUnavailable
from setup_engine.local_key import MAKE_LOCAL_KEY_TOOL, LocalKey
from setup_engine.make_login import MAKE_TEST_LOGIN_TOOL, TestLogin, literal_login
from setup_engine.project_secrets import SAVE_SECRET_TOOL, ProjectSecrets
from setup_engine.prose import narration, wants_finish, words  # noqa: F401 -- a test seam
from setup_engine.quick_reply import QuickReply
from setup_engine.sequence import Sequence
from setup_engine.session_open import READ_CAP, open_session  # noqa: F401
from setup_engine.shell import CALL_CAP, SetupShell, until_cancelled
from setup_engine.turns import DONE, PAUSED, STOPPED, WAITING, WORKING  # noqa: F401

_READS = {
    'read_file': lambda a: a.get('path') or '.',
    'list_files': lambda a: (a.get('path') or '.').rstrip('/') + '/',
    'grep_code': lambda a: f'search for {a.get("pattern") or ""}',
}

log = logging.getLogger(__name__)

#: Nobody has said anything for this long while it waits: pause and let the box go.
IDLE_S = 30 * 60


class Conversation:
    """One setup run as a conversation. `run(first)` blocks until it pauses or is stopped;
    `say`, `answer` and `stop` are safe from any other thread while it runs.

    `digest` seeds a resumed run with the paused one's. `save_secret(name, value)` / `reload_env() -> dict` are
    the plane's app-env (`project_secrets`). Every event leaves through `redactor`.
    """

    def __init__(
        self,
        repo: str,
        *,
        project=None,
        model: str = '',
        oauth_token='',
        provider_keys: dict | None = None,
        codex_auth: str = '',
        base_urls: dict | None = None,
        endpoint: dict | None = None,
        window: int | None = None,
        on_event=None,
        env: dict | None = None,
        machine=None,
        scratch_root: str | None = None,
        approved=(),
        cancel=None,
        tool_call_cap: int = CALL_CAP,
        hold_s: float = ASK_HOLD_S,
        idle_s: float = IDLE_S,
        digest: str = '',
        save_secret=None,
        reload_env=None,
        autonomy: str = 'manual',
        runtimes=None,
        prior_runtimes: dict | None = None,
        branch: dict | None = None,
        image=None,
    ):
        self.repo = repo
        #: 'auto' runs machine-level steps without asking; 'manual' asks (R439).
        self.autonomy = autonomy if autonomy in AUTONOMY else 'manual'
        self.project = project
        self.model = model or setup_agent.setup_model(project)
        if not self.model:
            raise PlannerUnavailable(NO_MODEL)
        self.oauth_token = oauth_token
        #: The project's own key for the provider `model` belongs to, for a runner that is
        #: not Claude's (`open_session`).
        self.provider_keys = dict(provider_keys or {})
        #: A ChatGPT sign-in (codex's auth.json) an OpenAI model spends in place of a key.
        self.codex_auth = codex_auth
        #: `{provider: address}` when that key is a job token for Varic's proxy (a box).
        self.base_urls = dict(base_urls or {})
        #: The project's own server as the plane hands it over (`owned_runner`), or {}.
        self.endpoint = dict(endpoint or {})
        #: The model's window from a gateway's listing (`setup_models.window_for`), or None.
        self.window = window
        self.env = dict(env or {})
        self.redactor = Redactor()
        self.redactor.seed(self.env)
        raw = on_event or (lambda ev: None)
        self._seq = Sequence(lambda ev: raw(self.redactor.event(ev)))
        self._emit = self._seq.emit
        #: The person said to finish; cleared once a message's turn has acted on it.
        self._finish = False
        self._machine_spec = machine
        self.scratch_root = scratch_root
        self.approved = list(approved or ())
        self.cancel = cancel or threading.Event()
        self.tool_call_cap = tool_call_cap
        self.idle_s = idle_s
        self.resumed_from = digest
        #: The plane's runtime store (`runtime_install.StoreConfig`), None for no pre-step;
        #: `prior_runtimes` is the last saved recipe's `plan.runtimes`.
        self.runtimes = runtimes
        self.prior_runtimes = dict(prior_runtimes or {})
        #: What the pre-step put first on the PATH (`runtime_prep.Prepared`), once opened.
        self.prepared = None
        #: The branch checked out (`setup_core.branch_facts`), and what production runs
        #: (`runtimes_deploy.Evidence`) on which machine (`deploy_turn.open_`).
        self.branch, self.deploy, self.here = dict(branch or {}), None, {}
        #: A box's `image_turn.ImageCtx`; `chosen` is the repository's own image once built.
        self.image_ctx, self.chosen = image, None
        self.inbox = Inbox(
            self._emit,
            hold_s=hold_s,
            approved=self.approved,
            where='this Mac' if machine is None else 'the box',
            cancel=self.cancel,
        )
        self.inbox.on_hold = self._on_hold
        #: A message typed while a command runs is answered now from the run's state.
        self.quick = QuickReply(self, self._seq.aside)
        self.inbox.auto = self.autonomy == 'auto'
        self._first = ''
        self.secrets = ProjectSecrets(
            self.redactor,
            self._emit,
            self.env,
            persist=save_secret,
            reload=reload_env,
            heard=self._heard,
        )
        #: The database the repository declares (`dbdetect`), read when the workspace opens.
        self.db: dict | None = None
        self.test_login = TestLogin(self.secrets, lambda: dbdetect.remote(self.db))
        self.local_key = LocalKey(self.secrets)
        self.state = WORKING
        #: The latest judged outcome, or None.
        self.outcome: dict | None = None
        #: The latest round's words, held until it is known whether the turn ended on them.
        self._held = ''
        #: The last answer that carried a result block, as the agent wrote it, for Varic to
        #: judge again (`turns.again`). UNREDACTED: never emitted, stored or digested.
        self._answer = ''
        #: Where the command log stood when that answer came: what ran after it, it predates.
        self._answer_at = 0
        self._ws = self.shell = self.session = self.machine = None
        #: The runtime batch installing before any shell opens, and since when (`live`).
        self.installing, self.installing_at = '', 0.0
        #: Set once everything the run opened is closed -- after `run` returns, on a Stop.
        self.torn = threading.Event()

    # -- the person's side -------------------------------------------------------------------
    def say(self, text: str, secrets=(), kept=()) -> None:
        """`secrets`: names the plane lifted out of `text` and stored (`redact.lift`); `kept`:
        names it lifted but did not store, because the project has them already."""
        if secrets:
            self.inbox.tell(self.secrets.loaded(secrets))
        if kept:
            self.inbox.tell(self.secrets.kept(kept))
        if wants_finish(text):
            self._finish = True
            if self.shell is not None:
                self.shell.finish_now = True
        self.inbox.say(text)
        self.quick.heard(text)

    def _heard(self) -> list:
        """Everything the person typed this run: their messages and their answers."""
        said = [e.get('said') or e.get('answered') for e in self.inbox.transcript]
        return [self._first, *(str(t) for t in said if t)]

    def answer(self, ask_id: str, value, secrets=(), kept=()) -> bool:
        """`secrets`/`kept`: what the plane lifted out of an ordinary answer, as for `say`."""
        if secrets:
            self.inbox.tell(self.secrets.loaded(secrets))
        if kept:
            self.inbox.tell(self.secrets.kept(kept))
        ask = next((a for a in self.inbox.pending() if a['id'] == ask_id), None)
        if ask is not None and ask['kind'] == 'secret':
            # The value, if the card sent one, is saved here and never goes further.
            value = self.secrets.answered(ask['name'], value)
        return self.inbox.answer(ask_id, value)

    def set_autonomy(self, value: str) -> None:
        return turns.set_autonomy(self, value)

    def stop(self) -> None:
        """Stop pressed: refuse every further command and let go of the turn in flight. Never
        blocks: the interrupt waits on the CLI, and Stop is answered before it lands."""
        self.cancel.set()
        self.inbox.wake()
        self._interrupt()

    def quit(self) -> None:
        """The app is quitting: Stop, and take the model CLI down now. A polite disconnect
        outlives the process and leaves the CLI orphaned (Run 3: ~30 s after Cmd+Q)."""
        self.stop()
        session = self.session
        if session is not None:
            session.kill()

    def _interrupt(self) -> None:
        session = self.session
        if session is not None:
            threading.Thread(target=session.interrupt, daemon=True, name='setup-interrupt').start()

    # -- the run -----------------------------------------------------------------------------
    def run(self, first: str = '', *, echo: bool = False, secrets=(), kept=()) -> dict | None:
        """Take `first` and every later message until paused or stopped. Returns the latest
        outcome; `state` says how it ended. `echo`: `first` is the person's own words, so it
        goes in the transcript as said (an auto-try's empty first, or an answer turned into a
        message, does not). `secrets`/`kept`: what the plane lifted out of `first` (`say`)."""
        self._first = first
        if echo and first.strip():
            self.inbox.transcript.append({'said': first})
            self._emit({'event': 'you_said', 'text': first})
        try:
            if self.cancel.is_set():
                return self._end(STOPPED)
            # Before anything can fail: a credential the plane lifted out of `first` is saved
            # already, and the thread says so even when the run cannot start.
            loaded = self.secrets.loaded(secrets) if secrets else ''
            told = '\n'.join(t for t in (loaded, self.secrets.kept(kept)) if t)
            try:
                if not self._open():
                    return self._end(STOPPED if self.cancel.is_set() else PAUSED)
            except RuntimeStop as exc:
                return runtime_turn.blocked(self, exc.sentence)
            deploy_turn.announce(self)
            message = self._first_prompt(first) + (f'\n\n{told}' if told else '')
            fresh = True
            while True:
                self._message(message, fresh=fresh)
                if self.cancel.is_set():
                    return self._end(STOPPED)
                self._settle()
                if not self.inbox.wait(turns.linger(self), self.cancel):
                    return self._end(STOPPED if self.cancel.is_set() else PAUSED)
                self._set(WORKING)
                message = self.inbox.take()
                fresh = self.inbox.took_person
        finally:
            if self.cancel.is_set():
                # Stopped is said already; the session's disconnect and the services' TERM
                # grace took a minute and more (Run 3), so they finish behind it.
                threading.Thread(target=self._close, daemon=True, name='setup-teardown').start()
            else:
                self._close()

    def digest(self) -> str:
        """What a resumed run needs to pick up where this one paused (`digest.digest`)."""
        return digest_of(self)

    # -- internals ---------------------------------------------------------------------------
    def _set(self, state: str) -> None:
        self.state = state

    def _first_prompt(self, first: str) -> str:
        deploy, branch = deploy_turn.facts(self)
        prompt = task_prompt(
            self.shell.root,
            contained=self.machine is not None,
            note=first,
            approved=self.approved,
            db=dbdetect.facts_block(self.db),
            runtimes=self.prepared.facts + frontends.facts(frontends.root_of(self.shell)),
            deploy=deploy,
            branch=branch,
            env=self.env,
            image=self.chosen is not None,
            vm=getattr(self.machine, 'plane', '') == 'vm',
            memory=getattr(self.machine, 'memory', ()),
        )
        if self.resumed_from:
            prompt += (
                '\n\nThis continues a setup conversation that paused. The workspace is fresh, '
                'so redo what is needed. What happened before:\n' + self.resumed_from
            )
        return prompt

    def _open(self) -> bool:
        """False: the laptop's runtime question is still open, so nothing else was opened."""
        self._ws = setup_agent._Workspace(self.repo, self.scratch_root)
        spec = self._machine_spec
        try:
            deploy_turn.open_(self)
            self.chosen = image_turn.open_(self)
            if self.cancel.is_set():  # Stop on its card or mid-build: nothing more is opened
                return False
            # Before the machine: the cage has to start with the store mounted (plan §2).
            self.prepared = runtime_turn.open_(self)
            if self.prepared is None:
                return False
            more = {'runtimes': self.prepared} if self.runtimes is not None else {}
            if self.chosen is not None:
                more['chosen'] = self.chosen
            self.machine = spec(self._ws.path, **more) if callable(spec) else spec
        except BaseException:
            self._ws.close()
            self._ws = None
            raise
        self.shell = SetupShell(
            self._ws.path,
            machine=self.machine,
            consent=self.inbox.consent,
            on_event=self._emit,
            env=self.env,
            cancel=self.cancel,
            inbox=self.inbox,
            extras=self._extras(),
            redact=self.redactor.text,
        )
        self.secrets.machine = self.shell.machine
        if self.machine is None and self.prepared.path_prefix:
            self.shell.machine.use_runtimes(self.prepared)
        self.shell.call_cap = self.tool_call_cap
        self.db = dbdetect.detect(self._ws.path, self.env)
        self.inbox.root, self.inbox.env = self.shell.root, getattr(self.shell.machine, 'env', {})
        self.inbox.probe, self.inbox.on_late = self.shell._probe, self.shell.answered
        # One compose project per project, the same every run: reruns reuse its containers.
        self.inbox.env.setdefault(
            'COMPOSE_PROJECT_NAME',
            compose_project_name(self.repo, getattr(self.project, 'id', None)),
        )
        self.shell.guard = lambda argv: (
            literal_login(argv) or dbdetect.refusal(argv, self.db, self.shell.root)
        )
        self._emit(
            {
                'event': 'scanned',
                'workspace': self._ws.path,
                'worktree': self._ws._worktree,
                'where': getattr(self.machine, 'where', 'this machine'),
            }
        )
        self._started = time.monotonic()
        if self.shell.root != self._ws.path:
            from llm_core import tools as read_tools

            # The cage's `/work/app` is where its commands run; the read tools read the same
            # files here, so a read of `/work/app/x` is a read of `x`.
            read_tools.ALIASES[str(self._ws.path)] = self.shell.root
        self.session = open_session(
            model=self.model,
            project_root=self._ws.path,
            oauth_token=self.oauth_token,
            shell=self.shell,
            on_status=self._status,
            on_round=self._round,
            on_tool=self._seq.tool,
            provider_keys=self.provider_keys,
            codex_auth=self.codex_auth,
            base_urls=self.base_urls,
            endpoint=self.endpoint,
            cancel=self.cancel,
            window=self.window,
        )
        return True

    def _extras(self) -> dict:
        return {
            'read_url': (web.READ_URL_TOOL, lambda args: web.tool(args, self._emit)),
            'save_secret': (SAVE_SECRET_TOOL, self.secrets.tool),
            'make_test_login': (MAKE_TEST_LOGIN_TOOL, self.test_login.tool),
            'make_local_key': (MAKE_LOCAL_KEY_TOOL, self.local_key.tool),
        }

    def _on_hold(self, holding: bool) -> None:
        return turns.on_hold(self, holding)

    def _shown(self, path: str) -> str:
        """A path as the person reads it: relative to the repository, never a temp folder."""
        bases = [b for b in (self.shell and self.shell.root, self._ws and self._ws.path) if b]
        for base in bases + [os.path.realpath(b) for b in bases]:
            if path == base or path.startswith(base.rstrip('/') + '/'):
                return os.path.relpath(path, base)
        return path

    def _status(self, name, inp) -> None:
        inp = dict(inp or {})
        if inp.get('path'):
            inp['path'] = self._shown(str(inp['path']))
        self._emit({'event': 'thinking', 'call': name, 'what': inp.get('path', '')})
        if name in _READS:
            # The scan's rows: what it read, as it reads, in the thread after a reload too.
            what = _READS[name](inp)
            self._emit({'event': 'step_finished', 'id': f'read {what}'[:80], 'state': 'ok'})

    def _round(self, round_text: str, tool_ids=()) -> None:
        """One model message. With tool calls in it, its words are not the turn's last: they go
        out now, ahead of what those calls did (`Sequence`). Without, they are held until it is
        known whether the turn ended on them."""
        text = words(round_text)
        if not tool_ids:
            if text:
                self._release()
                self._held = text
            return
        said = [t for t in (self._held, text) if t and not self.cancel.is_set()]
        self._held = ''
        self._seq.round(tool_ids, [{'event': 'said', 'text': t} for t in said])

    def _release(self, judged=False) -> None:
        return turns.release(self, judged)

    def _close(self) -> None:
        """Services first (they hold ports), the model session last (its disconnect is the
        slow part, and a turn let go at Stop can hold it)."""
        opened = self._ws is not None
        if opened and self.shell is not None and self.shell.root != self._ws.path:
            from llm_core import tools as read_tools

            read_tools.ALIASES.pop(str(self._ws.path), None)
        for part in (self.shell, self._ws, self.session):
            if part is None:
                continue
            try:
                part.close()
            except Exception:  # noqa: BLE001 -- teardown must reach every part
                log.warning('setup teardown: %s would not close', type(part).__name__)
        self.session = self._ws = None
        if self.prepared is not None:
            self.prepared.release()
        if opened:
            self._emit({'event': 'torn_down'})
        self.torn.set()

    def _turn(self, prompt: str, cap: int = READ_CAP) -> str:
        result = until_cancelled(self.cancel, lambda: self.session.say(prompt, cap))
        if self.cancel.is_set():
            self._interrupt()
        return (getattr(result, 'text', '') or '').strip()

    def _message(self, prompt: str, fresh: bool = True) -> None:
        return turns.message(self, prompt, fresh)

    def _judge(self, text: str, wait_s=None) -> dict | None:
        """Varic's verdict on one answer, stored as `outcome`. None when the answer carries
        no result block: a question for the person, not a failed setup."""
        runbook, res, problems = setup_agent.parse_result(text)
        if not res and not setup_agent._RESULT_RE.search(text or ''):
            return None
        self._answer, self._answer_at = text, len(self.shell.log)
        end_passed, details = setup_agent._judge(
            res,
            problems,
            self.shell.root,
            self._emit,
            self.machine,
            wait_s=0 if self.cancel.is_set() else wait_s,
            env=getattr(self.shell.machine, 'env', None),
        )
        # Masked once, here: the outcome leaves as the done frame, the H5 answer and the digest.
        self.outcome = self.redactor.event(
            verdict.outcome(
                res, runbook, problems, text, end_passed, details, self, time.monotonic()
            )
        )
        return self.outcome

    def _settle(self) -> None:
        runtime_turn.stamp(self)
        return turns.settle(self)

    def _end(self, state: str) -> dict | None:
        return turns.end(self, state)
