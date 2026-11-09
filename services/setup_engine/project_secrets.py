"""A credential given to setup becomes a project secret, live in the very next command.

Two doors in. PREFERRED: the agent asks with `ask_user(kind='secret', name=...)`; the page's
secret card saves the value straight to the project's environment and answers `saved`, so the
value never passes through the model. `reload` then fetches the project's env again (the laptop's
sealed `app_env`; on a box, the unit's credential) and the value is injected. FALLBACK: the person
typed it into the chat, so the model has it already -- `save_secret(name, value)` hands it to the
plane's `persist` (the laptop's app-env; on a box, up to Varic on the next beat).

Either way the value is merged into the machine's env -- both machines read it per command -- is
added to the run's `Redactor`, so nothing shows it back, and `secret_saved` goes out by NAME.
"""

from __future__ import annotations

import logging
import re
import secrets

from setup_core import transcript as tx
from setup_core.redact import unsafe_name

log = logging.getLogger(__name__)

SAVE_SECRET_TOOL = {
    'name': 'save_secret',
    'description': (
        'Save a credential the person typed into the chat (a password, an API key, a database '
        'URL) as a project secret. It goes into the environment of every later command under '
        '`name` and is never shown back. Only a value the PERSON typed, exactly as they typed '
        'it, and only a name the project does not have yet. To ask for a secret they have not '
        'given, or to replace one the project has, use ask_user with kind "secret".'
    ),
    'input_schema': {
        'type': 'object',
        'properties': {
            'name': {
                'type': 'string',
                'description': 'the environment variable, e.g. DATABASE_URL',
            },
            'value': {'type': 'string'},
        },
        'required': ['name', 'value'],
    },
}

_NAME = re.compile(r'^[A-Za-z_][A-Za-z0-9_]{0,127}$')


def valid_name(name: str) -> bool:
    return bool(_NAME.match(str(name or '')))


def refusal(name: str) -> str:
    """Why no door may save `name`, or ''."""
    if not valid_name(name):
        return f'{name!r} is not an environment variable name'
    return unsafe_name(name)


class ProjectSecrets:
    """`persist(name, value)` stores a value (raising with a sentence when the plane refuses it);
    `reload() -> dict` is the project's env as stored now. Either may be None: an in-memory run.
    `heard() -> list` is everything the person typed this run: the only values the tool saves."""

    def __init__(self, redactor, emit, env: dict, *, persist=None, reload=None, heard=None):
        self.redactor = redactor
        self._emit = emit
        self.env = env
        self._persist = persist
        self._reload = reload
        self._heard = heard or (lambda: [])
        self.machine = None
        #: The names saved during this run, for the digest a later run starts from.
        self.saved: list = []

    def _inject(self, name: str, value: str) -> None:
        self.redactor.add(value, sure=True)
        self.env[name] = value
        if self.machine is not None:
            self.machine.env[name] = value
        if name not in self.saved:
            self.saved.append(name)
        self._emit({'event': 'secret_saved', 'name': name})

    def loaded(self, names) -> str:
        """Secrets the plane already stored from the person's message (`redact.lift`): fetched,
        injected, and said to the agent by name. The value never reaches the model."""
        names = list(names or ())
        try:
            stored = (self._reload() if self._reload is not None else self.env) or {}
        except Exception:
            # The env this run started with already has them when it started after the save.
            if any(not self.env.get(n) for n in names):
                raise
            stored = self.env
        told = []
        for name in names:
            if stored.get(name):
                self._inject(name, str(stored[name]))
                told.append(tx.secret_message(name, tx.SAVED))
            else:
                log.warning('secret %s from a message is not in the project env', name)
        return '\n'.join(told)

    def kept(self, names) -> str:
        """Names the person typed a NEW value for that the project already has: not replaced
        (a message is not a decision to overwrite), so the agent asks with the card."""
        return '\n'.join(
            f'A new value was typed for `{n}`, which the project already has, so Varic did '
            f'not replace it. If the new one should replace it, ask with ask_user, kind "secret", '
            f'name {n}.'
            for n in names or ()
        )

    def save(self, name: str, value: str) -> None:
        """Save and inject. The card's door: it may replace what the project has."""
        why = refusal(name)
        if why:
            raise ValueError(why)
        if not value:
            raise ValueError('there is no value to save')
        self.redactor.add(value, sure=True)
        if self._persist is not None:
            self._persist(name, value)
        self._inject(name, value)

    def generated(self, name: str, make=None) -> str:
        """A value VARIC makes (a test login), saved like any secret. The project's own value
        wins, so a login made on an earlier run is the same login now."""
        value = str(self.env.get(name) or '')
        if value:
            self._inject(name, value)
            return value
        value = make() if make is not None else secrets.token_urlsafe(18)
        self.save(name, value)
        return value

    def alias(self, alias: str, name: str) -> None:
        """`name`'s value also under `alias`, for this run's commands only: the name the
        project's own account command reads (`DJANGO_SUPERUSER_PASSWORD`)."""
        if self.machine is not None:
            self.machine.env[alias] = self.env[name]

    def tool(self, args: dict) -> tuple[str, bool]:
        """The model's door: only what the person typed, and only a name that is new."""
        name = str((args or {}).get('name') or '').strip()
        value = str((args or {}).get('value') or '')
        try:
            if name in self.env:
                raise ValueError(
                    'the project already has it. To replace it, ask with ask_user, '
                    f'kind "secret", name {name}'
                )
            if value.strip() and not any(value in str(t) for t in self._heard()):
                raise ValueError(
                    'that value was not typed in this chat. Save only what was typed, exactly; '
                    'to get one they have not given, ask with ask_user, kind "secret"'
                )
            self.save(name, value)
        except Exception as exc:  # noqa: BLE001 -- the plane's refusal is a sentence for the model
            # Never `NAME: reason` -- that is the shape the mask reads as an assignment.
            why = getattr(exc, 'detail', exc)
            return f'varic did not save {name or "the secret"}, because {why}', True
        return tx.secret_message(name, tx.SAVED), False

    def answered(self, name: str, value) -> str:
        """A secret card's answer, as the transcript and the model may see it: `saved` or
        `skipped`, never the value. `saved` means the card stored it: fetch it and inject. Any
        other text is the value itself, typed where the card expected it: saved like one."""
        text = '' if value is None else str(value)
        if text == tx.SAVED:
            stored = (self._reload() if self._reload is not None else {}) or {}
            if stored.get(name):
                self._inject(name, str(stored[name]))
                return tx.SAVED
            log.warning('secret card said saved but %s is not in the project env', name)
            return 'skipped'
        if text.strip().lower() in tx.DECLINED:
            return 'skipped'
        try:
            self.save(name, text)
        except Exception:  # noqa: BLE001 -- refused by the plane: said as not given
            log.warning('secret %s from a card could not be saved', name, exc_info=True)
            return 'skipped'
        return tx.SAVED
