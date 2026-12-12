"""What the person says to a setup that is running, and the questions it puts to them.

Two doors in, one door out. The person's side `say`s and `answer`s from any thread; the agent's
side meets both inside its own tool calls. `SetupShell.call` appends whatever was said since the
last call to the tool result it returns (`drain`), so a message typed mid-run lands within one
command instead of after the whole turn -- and whatever is still queued when the turn ends
becomes the next message into the same conversation.

An ask never blocks for long. `ask` and `consent` hold up to `ASK_HOLD_S` for the answer: a yes
inside the hold runs the command in the same tool call; past it the tool says "no answer yet"
and the card stays open. A late answer is not lost -- it arrives as a message, and a late yes
to a command is added to the approved list so the agent can simply run it again.
"""

from __future__ import annotations

import os
import re
import threading
import time
import uuid

from setup_core import registry
from setup_core import transcript as tx
from setup_core.ask_copy import (
    always_asks,
    ended,
    grant_key,
    listing_argv,
    permission_question,
    recommends,
    whose_question,
)
from setup_engine.declines import AUTO_YES as AUTO_YES
from setup_engine.declines import DECLINE_PROP, _yes, declined, declines
from setup_engine.project_secrets import refusal, valid_name
from setup_engine.spellings import late, masked, shape

#: How long an ask holds its tool call open for an answer before the agent carries on.
ASK_HOLD_S = 120.0

#: Words that say HOW a command runs, not what it acts on: a question naming what a refused
#: command acts on ("installing serve globally?") is that command asked again.
_HOW = frozenset(
    'npm npx pnpm yarn bun pip pip3 uv brew apt apt-get sudo install i add run exec rm'.split()
)
_WORD = re.compile(r'[\w@./:+-]+')
#: What a prose question says when it asks to start containers again.
_CONTAINER_TALK = re.compile(r'\b(docker|compose|podman|containers?)\b', re.I)
#: A question asking leave to do something, not about how or which.
_PERMISSION = re.compile(
    r'\b(?:shall|should|can|may|could) (?:i|we)\b|\bok(?:ay)? (?:to|if)\b'
    r'|\b(?:want|like) me to\b'
    r'|\bgo ahead\b|\ballow\b|\bpermission\b',
    re.I,
)
#: Words that make it a question about something ELSE: a file, a profile, data, another thing.
_OTHER_SCOPE = re.compile(
    r'\b(?:file|profile|volumes?|images?|network|which|what|delete|remove|prune|down|stop|kill'
    r'|other|another|different|reset|drop)\b',
    re.I,
)
_START = re.compile(r'\b(?:start|run|bring|launch|spin|build|pull|up)\b', re.I)

#: The database choice's third option (`agent_prompt._DATABASE_ON_LAPTOP`). Picked, no database
#: is touched after: nothing asked about one, no database client run.
PLACEHOLDER = 'Skip it with a placeholder'
_DB_TALK = re.compile(r'\b(databases?|postgres\w*|mysql|mariadb|redis|mongo\w*|psql)\b', re.I)
_DB_PROGRAMS = frozenset(
    'psql createdb createuser dropdb dropuser pg_ctl initdb postgres mysql mysqladmin '
    'redis-cli redis-server mongod mongosh'.split()
)
_NO_DB = (
    'A placeholder was chosen for the database: no database is touched -- no users, no '
    'databases, no migrations or seeds against one, no more questions about one. Put a '
    'placeholder URL where the project reads it, list it in `invented`, and finish.'
)

ASK_TOOL = {
    'name': 'ask_user',
    'description': (
        'Ask the person a question you cannot answer from the repository -- a decision, a '
        'value only they know, which of two ways they want. Always give the answer you '
        'recommend. Waits a short while for the answer; if none comes, carry on with what '
        'does not depend on it or end your turn, and the answer arrives as a message. Never '
        'ask about a command varic already asked about: its card covers every spelling. For a '
        'credential (password, API key, token) use kind "secret" with the variable `name`: the '
        'person saves it straight to the project, you never see it, and it is in the '
        'environment of every command after.'
    ),
    'input_schema': {
        'type': 'object',
        'properties': {
            'question': {'type': 'string'},
            'options': {'type': 'array', 'items': {'type': 'string'}},
            'recommended': {'type': 'string', 'description': 'the answer you would pick'},
            'decline': DECLINE_PROP,
            'kind': {'type': 'string', 'enum': ['question', 'secret']},
            'name': {
                'type': 'string',
                'description': 'kind "secret" only: the environment variable, e.g. STRIPE_KEY',
            },
        },
        'required': ['question'],
    },
}


def _means(value) -> str:
    return f' -- {_NO_DB}' if str(value).startswith(PLACEHOLDER) else ''


class Inbox:
    """The person's messages and answers, and the asks the run has open.

    `emit` receives `you_said`, `needs_you` (an ask: id, kind, question, options, recommended,
    and for a permission the command as `name`, its kind as `key` and the classifier's `why`),
    `answered` and `ask_closed` (withdrawn unanswered when the run finished or stopped).
    `approved` is the command text the person has already said yes to. `cancel` is the run's
    Stop: a held ask lets go the moment it is set.
    """

    def __init__(
        self, emit=None, *, hold_s: float = ASK_HOLD_S, approved=(), where='this Mac', cancel=None
    ):
        self._emit = emit or (lambda ev: None)
        self._cancel = cancel
        #: The machine a permission card names: 'this Mac', or the box a cage runs on.
        self.where = where
        self.hold_s = hold_s
        #: The KINDS of action said yes to this run (`ask_copy.grant_key`): a yes to `docker
        #: compose up` covers `docker-compose up` and a retry. What always asks keys exactly.
        #: A registry login's yes never outlives its run (`registry_login`).
        self.approved = {
            grant_key(str(a))
            for a in approved or ()
            if str(a).strip() and not str(a).startswith(registry.PREFIX)
        }
        #: Commands the person said no to. The refusal stands: asked again, not put to them again.
        self.refused: set = set()
        #: Their kinds: a no to one spelling is a no to every spelling.
        self.refused_keys: set = set()
        #: Inline code said no to, by `spellings.shape`: re-written code is the same no.
        self.refused_shapes: set = set()
        #: They chose a placeholder database (`PLACEHOLDER`).
        self.no_db = False
        #: Auto (R439): a machine-level step runs without a card, and says so. What always
        #: asks (`ask_copy.always_asks`) and every secret still ask.
        self.auto = False
        self._cv = threading.Condition()
        self._queue: list = []
        self._open: dict = {}
        self._held: dict = {}
        self._seq = 0
        #: Unique per run: the transcript outlives runs, and answers are matched by id.
        self._run = uuid.uuid4().hex[:6]
        #: Every exchange, in order: what `digest` is built from when the run pauses.
        self.transcript: list = []
        #: The project folder and the env its commands see: what `always_asks` judges by.
        self.root = ''
        self.env: dict = {}
        #: Commands that run a script this setup wrote, which asks: `{command: card question}`.
        self.sticky: dict = {}
        #: The last `take` held something the PERSON said, not only Varic's own notes: only
        #: that starts a new message's budget.
        self.took_person = False
        self._person = False
        #: Told True while an ask holds a tool call for the person, False after.
        self.on_hold = None
        #: `argv -> output` of a read-only command on the machine (`SetupShell._probe`).
        self.probe = None
        #: Told `(command, yes)` when a card that outlived its tool call is answered.
        self.on_late = None

    # -- the person's side -------------------------------------------------------------------
    def say(self, text: str) -> None:
        text = str(text or '').strip()
        if not text:
            return
        with self._cv:
            self._queue.append(text)
            self.transcript.append({'said': text})
            self._person = True
            self._cv.notify_all()
        self._emit({'event': 'you_said', 'text': text})

    def tell(self, text: str) -> None:
        """A message for the agent only -- Varic's, not the person's, so it is not echoed."""
        if str(text or '').strip():
            with self._cv:
                self._queue.append(str(text))
                self._cv.notify_all()

    def answer(self, ask_id: str, value) -> bool:
        """Answer an open ask. False when no such ask is open (answered already, or never)."""
        with self._cv:
            ask = self._open.pop(ask_id, None)
            if ask is None:
                return False
            self.transcript.append(
                {'asked': ask['question'], 'answered': value, 'declined': declined(ask, value)}
            )
            self.no_db = self.no_db or str(value).startswith(PLACEHOLDER)
            if ask['kind'] == 'permission':
                key = ask.get('key') or ask['name']
                if _yes(value):
                    self.approved.add(key)
                else:
                    self.refused.add(ask['name'])
                    self.refused_keys.add(key)
                    self.refused_shapes.add(ask.get('shape', ''))
            if ask_id in self._held:
                self._held[ask_id] = value
            else:
                self._queue.append(self._late(ask, value))
                if ask['kind'] == 'permission' and self.on_late is not None:
                    self.on_late(ask['name'], _yes(value))
            self._cv.notify_all()
        self._emit({'event': 'answered', 'id': ask_id, 'value': value})
        return True

    @staticmethod
    def _late(ask: dict, value) -> str:
        if ask['kind'] == 'secret':
            return tx.secret_message(ask['name'], value)
        if ask['kind'] != 'permission':
            return f'Your question "{ask["question"]}" was answered: {value}' + _means(value)
        tool = registry.tool_of_key(ask.get('key', ''))
        if tool:
            return registry.allowed(tool) if _yes(value) else registry.refused(tool)
        return late(ask, _yes(value))

    def covered(self) -> list:
        """The open permission cards Auto would have run: what a flip to Auto answers."""
        with self._cv:
            asks = list(self._open.values())
        return [
            a['id']
            for a in asks
            if a['kind'] == 'permission'
            and not registry.tool_of_key(a.get('key', ''))
            and not always_asks(str(a.get('name') or '').split(), root=self.root, env=self.env)
        ]

    def withdraw(self, why: str) -> list:
        """Close every open ask with no answer -- the run finished or stopped, so nothing is
        left "waiting for your answer" (R439 §6). Each leaves as `ask_closed`, never as an
        answer. Returns the ids closed."""
        with self._cv:
            closed = list(self._open)
            self._open.clear()
            self._cv.notify_all()
        for i in closed:
            self._emit({'event': 'ask_closed', 'id': i, 'why': why})
        return closed

    # -- the agent's side --------------------------------------------------------------------
    def pending(self) -> list:
        with self._cv:
            return [dict(a) for a in self._open.values()]

    def has_mail(self) -> bool:
        with self._cv:
            return bool(self._queue)

    def names_refused(self, question: str) -> str:
        """The refused command `question` asks about again, or ''."""
        text = str(question or '').lower()
        words = {w.rstrip('.:,') for w in _WORD.findall(text)}
        with self._cv:
            refused = list(self.refused)
        for cmd in refused:
            what = [t for t in cmd.lower().split() if not t.startswith('-') and t not in _HOW]
            if cmd.lower() in text or (what and all(w in words for w in what)):
                return cmd
        return ''

    def names_granted(self, question: str) -> str:
        """The granted kind `question` asks about again, or ''. A yes covers the kind for the
        rest of the run, so asking it again -- in prose or with `ask_user` -- is not put up."""
        text = str(question or '').lower()
        if not _PERMISSION.search(text) or _OTHER_SCOPE.search(text):
            # Only leave to do the very thing again is suppressed; a question about the
            # compose file, a profile, volumes or another container is a real question.
            return ''
        words = {w.rstrip('.:,?') for w in _WORD.findall(text)}
        with self._cv:
            granted = sorted(self.approved)
        for key in granted:
            if key == 'containers':
                if _CONTAINER_TALK.search(text) and _START.search(text):
                    return key
                continue
            kind, sep, what = key.partition(':')
            if not sep or ' ' in kind or key.startswith(registry.PREFIX):
                continue
            need = [w.lower() for w in _WORD.findall(what) if w.lower() not in _HOW]
            if need and all(w in words for w in need):
                return key
        return ''

    def wait(self, timeout: float, cancel=None) -> bool:
        """Block until a message is queued (True), `timeout` passes or `cancel` is set."""
        with self._cv:
            end = None if timeout is None else time.monotonic() + timeout
            while not self._queue:
                if cancel is not None and cancel.is_set():
                    return False
                left = 1.0 if end is None else min(1.0, end - time.monotonic())
                if left <= 0:
                    return False
                self._cv.wait(left)
            return True

    def wake(self) -> None:
        """Rouse a `wait` so it re-reads its cancel flag now rather than on its next tick."""
        with self._cv:
            self._cv.notify_all()

    def take(self) -> str:
        """Everything queued, as one message, and the queue emptied."""
        with self._cv:
            said, self._queue = self._queue, []
            self.took_person, self._person = self._person, False
        return '\n\n'.join(said)

    def drain(self) -> str:
        """What arrived since the last tool call, as a suffix for the tool result, or ''."""
        said = self.take()
        if not said:
            return ''
        return (
            '\n\nNEW MESSAGE, typed while you were working. If it is a question, answer it in '
            'one or two lines first, then carry on with what you were doing. If it is an '
            'instruction, adjust to it now: it outranks what you inferred from the '
            'repository.\n' + said
        )

    def pose(
        self, question: str, *, options=(), recommended='', kind='question', held=False, **extra
    ):
        """Put a question to the person and return its id without waiting: the answer arrives
        as a message. `held`: `ask` is waiting on it in a tool call."""
        with self._cv:
            self._seq += 1
            ask_id = f'ask-{self._run}-{self._seq}'
            ask = {
                'id': ask_id,
                'kind': kind,
                'question': str(question),
                'options': [str(o) for o in options or ()],
                'recommended': str(recommended or ''),
                **extra,
            }
            marked = [str(d) for d in ask.pop('decline', ()) or () if str(d) in ask['options']]
            ask['declines'] = marked or declines(ask['options'])
            self._open[ask_id] = ask
            if held:
                self._held[ask_id] = None
        self._emit({'event': 'needs_you', 'ask': dict(ask)})
        return ask_id

    def _open_permission(self, key: str) -> str:
        """The open card already asking about this kind of action, held again, or ''."""
        with self._cv:
            for a in self._open.values():
                if a['kind'] == 'permission' and a.get('key', a.get('name')) == key:
                    self._held.setdefault(a['id'], None)
                    return a['id']
        return ''

    def open_like(self, argv) -> str:
        """An open card for this command re-written (`spellings.shape`): its command, or ''."""
        want, text = shape(argv), ' '.join(argv)
        with self._cv:
            return next((a['name'] for a in self._open.values() if a['kind'] == 'permission'
                         and a['name'] != text and a.get('shape') == want), '')  # fmt: skip

    def ask(self, question: str, **kw):
        """Put a question to the person; their answer, or None when the hold ran out. The same
        command asked while its card is still open waits on that card: one card, not two."""
        same = self._open_permission(kw['key']) if kw.get('kind') == 'permission' else ''
        ask_id = same or self.pose(question, held=True, **kw)
        if self.on_hold is not None:
            self.on_hold(True)
        try:
            return self._hold(ask_id)
        finally:
            if self.on_hold is not None:
                self.on_hold(False)

    def _hold(self, ask_id: str):
        end = time.monotonic() + self.hold_s
        while True:
            with self._cv:
                left = end - time.monotonic()
                if self._held.get(ask_id) is not None or left <= 0:
                    break
                self._cv.wait(min(1.0, left))
            # Outside the lock: a box's cancel asks the server, and the answer can carry a
            # message for this very inbox.
            if self._cancel is not None and self._cancel.is_set():
                break
        with self._cv:
            return self._held.pop(ask_id, None)

    def consent(self, argv, verdict, reason):  # noqa: ARG002
        """`SetupShell`'s consent: True / False, or None when the person has not answered."""
        text, key = ' '.join(argv), grant_key(argv, root=self.root, env=self.env)
        sticky, rec = self.sticky.get(text) or ('', 'no')
        if sticky:
            # A script this setup wrote with a line that asks: its exact command, every time.
            key = text
        every_time = bool(sticky) or always_asks(argv, root=self.root, env=self.env)
        if key in self.approved:
            if every_time:
                self.approved.discard(key)
            return True
        if key in self.refused_keys or text in self.refused:
            return False
        if masked(argv) and shape(argv) in self.refused_shapes:
            return False
        if masked(argv) and self.open_like(argv):
            return None
        if self.no_db and os.path.basename(argv[0]) in _DB_PROGRAMS:
            return False
        if self.auto and not every_time:
            self._emit({'event': 'auto_allowed', 'name': text, 'key': key})
            return True
        whose = ''
        if ended(argv) and not sticky:
            # Varic's own docker, never the agent's `argv[0]`: this runs before any answer.
            lists = listing_argv(argv) if self.probe else []
            listing = self.probe(lists) if lists else ''
            project = self.env.get('COMPOSE_PROJECT_NAME', '')
            whose = whose_question(argv, listing, project, where=self.where)
        value = self.ask(
            sticky or whose or permission_question(argv, where=self.where),
            options=('yes', 'no'),
            recommended=rec if sticky else recommends(argv, root=self.root),
            kind='permission',
            name=text,
            key=key,
            why=reason,
            shape=shape(argv),
        )
        if every_time and value is not None:
            self.approved.discard(key)
        return None if value is None else _yes(value)

    def ask_tool(self, args: dict) -> tuple[str, bool]:
        question = str((args or {}).get('question') or '').strip()
        if not question:
            return 'ask_user needs a question', True
        if (args or {}).get('kind') == 'secret':
            return self._ask_secret(question, str(args.get('name') or '').strip())
        if self.no_db and _DB_TALK.search(question):
            return f'Not asked. {_NO_DB}', True
        granted = self.names_granted(question)
        if granted:
            return (
                f'Not asked: they already said yes to this ({granted}) for this run, and that yes '
                'covers every spelling of it. Do not ask again -- in prose or with ask_user. Run it.',
                True,
            )
        again = self.names_refused(question)
        if again:
            return (
                f'Not asked: the answer to `{again}` was no, and a no is final. Do not ask for '
                'it again in any form -- not as the same command, not wrapped differently, not '
                'as a question. Do without it, or end your turn saying what it leaves undone.',
                True,
            )
        value = self.ask(
            question,
            options=(args or {}).get('options') or (),
            recommended=(args or {}).get('recommended') or '',
            decline=(args or {}).get('decline') or (),
        )
        if value is None:
            return (
                'Asked; no answer yet. Carry on with whatever does not depend on it, or end '
                'your turn -- the answer will arrive as your next message.',
                False,
            )
        return f'Answer: {value}' + _means(value), False

    def _ask_secret(self, question: str, name: str) -> tuple[str, bool]:
        if not valid_name(name):
            return 'a secret ask needs `name`, the environment variable it lands in', True
        if refusal(name):
            return f'varic will not ask for {name}: {refusal(name)}', True
        value = self.ask(question, kind='secret', name=name, why=question)
        if value is None:
            return (
                f'Asked for {name}; not saved yet. Carry on with what does not need it, or end '
                'your turn -- you will be told when it is saved.',
                False,
            )
        return tx.secret_message(name, value), False
