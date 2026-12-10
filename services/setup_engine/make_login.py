"""The local test login setup makes for an app whose first screen is a sign-in (R439 §7).

Varic generates it -- the agent never sees the password -- and keeps it as two masked project
secrets, so the next run and the runbook reuse the same login: `SETUP_TEST_USER`,
`SETUP_TEST_PASSWORD`. They are in the environment of every later command, and under whatever
names the project's own account command reads (`DJANGO_SUPERUSER_PASSWORD`). The agent creates
the account with that command; `login_ok` signs in with it. Never against a database that is not
local (`setup_core.dbdetect`).
"""

from __future__ import annotations

from setup_core.predicates_login import PASS_ENV, USER_ENV
from setup_engine.project_secrets import refusal

#: The test account's name: an email, so it serves a username field and an email field alike.
TEST_USER = 'varic-test@example.com'

RUNBOOK_LINE = (
    f'Test login: `${USER_ENV}` (password saved as the project secret `{PASS_ENV}`; both are '
    'in the project environment).'
)

MAKE_TEST_LOGIN_TOOL = {
    'name': 'make_test_login',
    'description': (
        'For an app whose first screen is a login. Varic makes the local test login -- '
        f'{USER_ENV} and {PASS_ENV} -- saves both as masked project secrets and puts them in '
        'the environment of every later command, also under the names you give in `as` (e.g. '
        f'{{"DJANGO_SUPERUSER_USERNAME": "{USER_ENV}", "DJANGO_SUPERUSER_EMAIL": "{USER_ENV}", '
        f'"DJANGO_SUPERUSER_PASSWORD": "{PASS_ENV}"}}). You never see the password. Then create '
        "the account with the project's own command (Django: `python manage.py createsuperuser "
        '--noinput`; Rails: its seed or a runner; Node: its seed or signup script) and prove a '
        'page past the login with a `login_ok` end check -- `login_url` for a sign-in form, '
        '`api_login_url` for an app that signs in through its API, `signup_url` when the '
        'project has no account command. Only against a local database.'
    ),
    'input_schema': {
        'type': 'object',
        'properties': {
            'as': {
                'type': 'object',
                'description': 'extra env NAME -> SETUP_TEST_USER or SETUP_TEST_PASSWORD',
                'additionalProperties': {'type': 'string', 'enum': [USER_ENV, PASS_ENV]},
            }
        },
    },
}


def literal_login(argv) -> str:
    """Why `argv` passes the test login's NAME where its value belongs, or ''. Commands get no
    shell, so `X=SETUP_TEST_PASSWORD` would set the literal word -- an account nobody can sign in
    to, or a password equal to its variable's name."""
    for token in argv or []:
        value = str(token).partition('=')[2] or str(token)
        if value.lstrip('$').strip('{}') in (USER_ENV, PASS_ENV):
            return (
                f'varic will not run this: `{token}` passes the name {value.lstrip("$")}, not '
                'the login -- commands get no shell to expand it. Call make_test_login with `as` '
                '(e.g. {"DJANGO_SUPERUSER_PASSWORD": "SETUP_TEST_PASSWORD"}) and the value is in '
                'the environment under that name.'
            )
    return ''


class TestLogin:
    """`remote() -> str` says why the database is not local, '' when it is (or unknown)."""

    def __init__(self, secrets, remote=None):
        self.secrets = secrets
        self._remote = remote or (lambda: '')
        #: A login was made (or reused) this run: the runbook says where it is.
        self.made = False

    def tool(self, args: dict) -> tuple[str, bool]:
        why = self._remote()
        if why:
            return f'varic will not make a test login: {why}', True
        aliases = (args or {}).get('as') or {}
        if not isinstance(aliases, dict):
            return '`as` must be an object of NAME: SETUP_TEST_USER or SETUP_TEST_PASSWORD', True
        for name, source in aliases.items():
            bad = refusal(name) or ('' if source in (USER_ENV, PASS_ENV) else f'{source!r}')
            if bad:
                return f'varic did not make the test login: `{name}` cannot carry it ({bad})', True
        try:
            self.secrets.generated(USER_ENV, lambda: TEST_USER)
            self.secrets.generated(PASS_ENV)
        except Exception as exc:  # noqa: BLE001 -- the plane's refusal is a sentence
            return f'varic did not make the test login, because {exc}', True
        for name, source in aliases.items():
            self.secrets.alias(name, source)
        self.made = True
        also = f' (also as {", ".join(aliases)})' if aliases else ''
        return (
            f'The test login is saved as project secrets {USER_ENV} and {PASS_ENV}{also}, in the '
            "environment of every command from now on. Create the account with the project's own "
            'command, then end with a login_ok check. Refer to them by name only.',
            False,
        )
