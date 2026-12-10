"""The versioned artifact: Predicate, Step, Requirement, Verified, SetupRecipe.

A SetupRecipe is a SIBLING of `preview_core.recipe.RunRecipe`, sharing its vocabulary and its
`to_dict`/`from_dict` discipline, and deliberately not an extension of it. The reasons are in
SETUP_RECIPE_PLAN.md §4; the short version is that putting a `dropdb` in an artifact something
else executes unattended is R372 wearing a hat.

Two ownership rules are encoded here rather than documented:

* `system_steps` are agent-owned and replaced WHOLESALE by a green capture. `user_steps` are
  human-owned, appended after them, and a capture cannot touch them (R374).
* `destructive` is not a field any caller sets. It is derived from argv by the classifier, so
  a model that forgets to declare a step dangerous cannot make it safe.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from setup_core.vocab import (
    SHELL,
)


@dataclass
class Predicate:
    """'Did it actually work' — evaluated by `setup_core.predicates`, never by a model.

    `contains` is not decoration. An `http_ok` that claims an app works MUST carry it: a 200
    from the app's own error boundary is the documented failure (BUILDING_SMART_FEATURES R7),
    and the Phase-0 benchmark reproduced it on the first repo tried — a Next.js app whose auth
    was entirely dead still answered 200 at its root.
    """

    kind: str
    url: str = ''
    status: int = 200
    contains: str = ''
    port: int = 0
    path: str = ''
    argv: list = field(default_factory=list)
    timeout_s: float = 10.0
    #: `login_ok` only: where to sign in, the env NAMES holding the test login, and the page
    #: past the login `contains` is looked for on. Names, never values.
    login_url: str = ''
    user_env: str = ''
    pass_env: str = ''
    then_url: str = ''
    #: An app whose sign-in is an API (a JS frontend over a backend): Varic posts the login
    #: there and keeps the cookie or token it answers with. `user_field` names the login's key
    #: (default: sent as both `email` and `username`). `app_url`: the frontend, which must
    #: answer too when it is not the backend. `signup_url`: no account command in the project,
    #: so Varic signs the test login up there first.
    api_login_url: str = ''
    user_field: str = ''
    app_url: str = ''
    signup_url: str = ''

    def to_dict(self) -> dict:
        out = {
            'kind': self.kind,
            'url': self.url,
            'status': self.status,
            'contains': self.contains,
            'port': self.port,
            'path': self.path,
            'argv': list(self.argv or []),
            'timeout_s': self.timeout_s,
        }
        if self.login_url or self.api_login_url:
            out.update(
                login_url=self.login_url,
                user_env=self.user_env,
                pass_env=self.pass_env,
                then_url=self.then_url,
            )
            for key in ('api_login_url', 'user_field', 'app_url', 'signup_url'):
                if getattr(self, key):
                    out[key] = getattr(self, key)
        return out

    @classmethod
    def from_dict(cls, d: dict) -> Predicate:
        d = d or {}
        return cls(
            kind=d.get('kind') or '',
            url=d.get('url') or '',
            status=int(d.get('status') or 200),
            contains=d.get('contains') or '',
            port=int(d.get('port') or 0),
            path=d.get('path') or '',
            argv=list(d.get('argv') or []),
            timeout_s=float(d.get('timeout_s') or 10.0),
            login_url=d.get('login_url') or '',
            user_env=d.get('user_env') or '',
            pass_env=d.get('pass_env') or '',
            then_url=d.get('then_url') or '',
            api_login_url=d.get('api_login_url') or '',
            user_field=d.get('user_field') or '',
            app_url=d.get('app_url') or '',
            signup_url=d.get('signup_url') or '',
        )


@dataclass
class Capture:
    """stdout of a step -> `${var}` for a later step. Ports and paths are variables with
    defaults, never literals: a recipe with 5434 baked in is wrong on the second machine."""

    var: str = ''
    regex: str = ''

    def to_dict(self) -> dict:
        return {'var': self.var, 'regex': self.regex}

    @classmethod
    def from_dict(cls, d: dict) -> Capture:
        d = d or {}
        return cls(var=d.get('var') or '', regex=d.get('regex') or '')


@dataclass
class Step:
    """One thing to do. `argv` is a LIST, always — never a string, never `shell=True`.

    That is not a style preference. Every rule in `setup_core.classify` reads a parsed argv,
    and a string handed to a shell re-opens all of them at once through `;`, `&&` and `$( )`.

    `precondition` is what makes a re-run safe: replay's most common invocation is the second
    one, after the first died at step 7, and without it the database is dropped again (R372).
    """

    id: str
    kind: str = SHELL
    argv: list = field(default_factory=list)
    cwd: str = ''
    env_names: list = field(default_factory=list)
    stdin: str = ''
    timeout_s: float = 300.0
    precondition: Predicate | None = None
    predicate: Predicate | None = None
    capture: Capture | None = None
    because: str = ''
    readiness: Predicate | None = None

    def to_dict(self) -> dict:
        return {
            'id': self.id,
            'kind': self.kind,
            'argv': list(self.argv or []),
            'cwd': self.cwd,
            'env_names': list(self.env_names or []),
            'stdin': self.stdin,
            'timeout_s': self.timeout_s,
            'precondition': self.precondition.to_dict() if self.precondition else None,
            'predicate': self.predicate.to_dict() if self.predicate else None,
            'capture': self.capture.to_dict() if self.capture else None,
            'because': self.because,
            'readiness': self.readiness.to_dict() if self.readiness else None,
        }

    @classmethod
    def from_dict(cls, d: dict) -> Step:
        d = d or {}
        return cls(
            id=d.get('id') or '',
            kind=d.get('kind') or SHELL,
            argv=list(d.get('argv') or []),
            cwd=d.get('cwd') or '',
            env_names=list(d.get('env_names') or []),
            stdin=d.get('stdin') or '',
            timeout_s=float(d.get('timeout_s') or 300.0),
            precondition=Predicate.from_dict(d['precondition']) if d.get('precondition') else None,
            predicate=Predicate.from_dict(d['predicate']) if d.get('predicate') else None,
            capture=Capture.from_dict(d['capture']) if d.get('capture') else None,
            because=d.get('because') or '',
            readiness=Predicate.from_dict(d['readiness']) if d.get('readiness') else None,
        )
