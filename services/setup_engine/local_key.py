"""The local signing key a framework will not start without (R530).

`DJANGO_SECRET_KEY`, Rails' `SECRET_KEY_BASE`, Laravel's `APP_KEY`: each signs this install's
own cookies and tokens and reaches no outside service, so a development copy is not something
to ask a person for, and not a made-up credential either. Varic makes one -- the agent never
sees it -- and keeps it as a masked project secret, so every later run signs with the same key.

It is stored as `SETUP_KEY_<NAME>` and handed to commands under the project's own name: some of
these names are ones the project's environment may not hold (`DJANGO_SECRET_KEY` is Varic's own
on a hosted project), and the stored name is never one of those.
"""

from __future__ import annotations

import secrets as _random

from setup_engine.project_secrets import refusal

#: Keys that sign or encrypt this install's own sessions and tokens, by the name each
#: framework reads. Nothing here is a login to a service somebody else runs.
LOCAL_KEYS = frozenset(
    {
        'DJANGO_SECRET_KEY',
        'SECRET_KEY',
        'SECRET_KEY_BASE',
        'APP_KEY',
        'APP_SECRET',
        'FLASK_SECRET_KEY',
        'NEXTAUTH_SECRET',
        'AUTH_SECRET',
        'SESSION_SECRET',
        'COOKIE_SECRET',
        'JWT_SECRET',
    }
)
STORED = 'SETUP_KEY_'

MAKE_LOCAL_KEY_TOOL = {
    'name': 'make_local_key',
    'description': (
        "For the framework's own local signing key, when the project has none saved: "
        + ', '.join(sorted(LOCAL_KEYS))
        + '. Varic makes a random development key, saves it as a masked project secret and '
        'puts it in the environment of every later command under that name. You never see it '
        'and never write it into a file: a container gets it as a bare NAME under '
        '`environment:` in a compose override. Not for an API key, a password or anything '
        'that reaches a real service -- ask for those.'
    ),
    'input_schema': {
        'type': 'object',
        'properties': {'name': {'type': 'string', 'description': 'e.g. DJANGO_SECRET_KEY'}},
        'required': ['name'],
    },
}


def is_local_key(name) -> bool:
    return str(name or '').strip().upper() in LOCAL_KEYS


class LocalKey:
    def __init__(self, secrets):
        self.secrets = secrets
        #: The names made (or reused) this run.
        self.made: list = []

    def tool(self, args: dict) -> tuple[str, bool]:
        name = str((args or {}).get('name') or '').strip()
        if not is_local_key(name):
            return (
                f"varic did not make `{name}`: it only makes a framework's own local signing "
                f'key ({", ".join(sorted(LOCAL_KEYS))}). Ask for anything else with ask_user, '
                'kind "secret".',
                True,
            )
        if self.secrets.env.get(name):
            return f"The project already has `{name}`: it is in every command's environment.", False
        stored = STORED + name
        try:
            if refusal(stored):
                raise ValueError(refusal(stored))
            # 50 url-safe bytes: longer than any of these frameworks asks for.
            self.secrets.generated(stored, lambda: _random.token_urlsafe(50))
        except Exception as exc:  # noqa: BLE001 -- the plane's refusal is a sentence
            return f'varic did not make `{name}`, because {exc}', True
        self.secrets.alias(name, stored)
        if name not in self.made:
            self.made.append(name)
        return (
            f'`{name}` is made: a local development key, in the environment of every command '
            'from now on. Pass it to a container by NAME (a bare `- '
            f'{name}` under `environment:` in the compose override), never write its value '
            'into a file, and do not list it in `invented` -- it is a real key for this '
            'install. Say in the runbook that a fresh machine needs its own random value.',
            False,
        )
