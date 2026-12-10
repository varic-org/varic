"""A secret given to setup is never shown back. Stdlib only, so every plane masks the same way.

Two nets. KNOWN values: every value the person saved during the run, and the project's own
variables whose NAME says secret (a `PORT=3000` masked everywhere would turn every URL into dots,
so a project value counts only when its name is `*KEY*`, `*TOKEN*`, `*SECRET*`, `*PASSWORD*`,
`DATABASE_URL` and the like). OBVIOUS assignments: `NAME=value` / `name: value` where the name
says secret, and a URL's password, masked without knowing the value -- which is what catches a
credential typed into the chat before anything saved it. The person's OWN words get one more:
"the password is hunter22" masks the word after a secret noun, because their echo goes out the
moment they send it, before the model has read it and saved the value.

Applied to what LEAVES the run (events, tool results, the transcript), never to what the
person's message hands the model: the model needs the value once to save it.
"""

from __future__ import annotations

import re

MASK = '••••'

#: A value shorter than this is never masked by value: "ab" would eat half the transcript.
_MIN = 4

_SECRET_NAME = (
    r'(?:[A-Za-z0-9]+_)*'
    r'(?:API_?KEY|KEY|TOKEN|SECRET|PASSWORD|PASSWD|PASS|PWD|CREDENTIALS?|AUTH|PRIVATE)'
    r'(?:_[A-Za-z0-9]+)*'
    r'|DATABASE_URL|[A-Za-z0-9_]*_DSN'
)
_NAME_RE = re.compile(rf'^(?:{_SECRET_NAME})$', re.IGNORECASE)
#: Names that hold a connection string: a secret only in its password (`file:./data.db` is not).
_CONN_RE = re.compile(r'^(?:DATABASE_URL|[A-Za-z0-9_]*_DSN)$', re.IGNORECASE)
_ASSIGN_RE = re.compile(
    rf'(?<![A-Za-z0-9_])({_SECRET_NAME})(\s*[=:]\s*)("[^"\n]*"|\'[^\'\n]*\'|[^\s"\',;`]+)',
    re.IGNORECASE,
)
_URL_PW_RE = re.compile(r'([a-z][a-z0-9+.-]*://[^\s:/@]*:)([^\s@/]+)(@)', re.IGNORECASE)
_SAID_RE = re.compile(
    r'(?<![A-Za-z0-9_])((?:pass(?:word|wd|phrase)?|pwd|token|secret|api[ _-]?key|key|credentials?)'
    r'(?:\s+(?:is|was|=|:)\s*|\s*[=:]\s*)["\']?)([^\s"\']+)',
    re.IGNORECASE,
)


def secret_name(name: str) -> bool:
    return bool(_NAME_RE.match(str(name or '')))


class Redactor:
    def __init__(self):
        self._values: set = set()

    def add(self, value, *, sure: bool = False, name: str = '') -> None:
        """Mask `value` from now on. `sure`: the person said it is secret (saved it)."""
        value = str(value or '')
        if not sure and _CONN_RE.match(str(name or '')):
            pw = _URL_PW_RE.search(value)
            value = pw.group(2) if pw else ''
        if len(value) >= _MIN and (sure or secret_name(name)):
            self._values.add(value)

    def seed(self, env: dict | None) -> None:
        for name, value in (env or {}).items():
            self.add(value, name=name)

    def known(self) -> frozenset:
        """The values masked by value: what a copy needs to mask the same (`add(sure=True)`)."""
        return frozenset(self._values)

    def text(self, s: str) -> str:
        if not s:
            return s
        for value in sorted(self._values, key=len, reverse=True):
            s = s.replace(value, MASK)
        s = _URL_PW_RE.sub(lambda m: m.group(1) + MASK + m.group(3), s)
        return _ASSIGN_RE.sub(
            lambda m: m.group(0) if _CONN_RE.match(m.group(1)) else m.group(1) + m.group(2) + MASK,
            s,
        )

    def said(self, s: str) -> str:
        """The person's own words: `text`, plus the word after a secret noun."""
        return _SAID_RE.sub(lambda m: m.group(1) + MASK, self.text(s)) if s else s

    def event(self, obj):
        """A masked COPY of an event (any nesting of dicts, lists and strings). The person's
        echo (`you_said`) and its transcript entry (`you`) are masked as `said`."""
        if isinstance(obj, str):
            return self.text(obj)
        if isinstance(obj, dict):
            if obj.get('event') == 'you_said' or obj.get('kind') == 'you':
                return {
                    k: self.said(v) if k == 'text' and isinstance(v, str) else self.event(v)
                    for k, v in obj.items()
                }
            return {k: self.event(v) for k, v in obj.items()}
        if isinstance(obj, (list, tuple)):
            return [self.event(v) for v in obj]
        return obj

    def scrub(self, items: list) -> None:
        """Rewrite a list (a transcript, a frame tail) in place, after a value was saved."""
        items[:] = [self.event(i) for i in items]


_ENV_ASSIGN_RE = re.compile(
    r'(?<![A-Za-z0-9_])([A-Z][A-Z0-9_]*)=("[^"\n]*"|\'[^\'\n]*\'|[^\s"\',;`]+)'
)
_URL_CRED_RE = re.compile(r'\b([a-z][a-z0-9+.-]*)://[^\s:/@]*:[^\s@/]+@[^\s"\'<>]+', re.IGNORECASE)
_SCHEME_NAME = {
    'postgres': 'DATABASE_URL',
    'postgresql': 'DATABASE_URL',
    'mysql': 'DATABASE_URL',
    'mariadb': 'DATABASE_URL',
    'redis': 'REDIS_URL',
    'rediss': 'REDIS_URL',
    'mongodb': 'MONGODB_URI',
    'mongodb+srv': 'MONGODB_URI',
    'amqp': 'AMQP_URL',
    'amqps': 'AMQP_URL',
}
_NOUN_NAME = {'token': 'TOKEN', 'secret': 'SECRET', 'credential': 'CREDENTIALS'}


def _noun(word: str) -> str:
    w = re.sub(r'[\s_-]+', '', word.lower()).rstrip('s')
    if w.startswith(('pass', 'pwd')):
        return 'PASSWORD'
    if 'key' in w:
        return 'API_KEY'
    return _NOUN_NAME.get(w, 'SECRET')


def _looks_secret(value: str) -> bool:
    return len(value) >= 6 and bool(re.search(r'[\d\W_]', value))


def lift(text: str) -> tuple[str, dict]:
    """`(text, {NAME: value})`: the credentials a person typed into a message, taken out.

    Run on every message BEFORE it is stored, queued or handed on, on both planes: the values go
    to the project's secrets (in every later command's environment, by name) and the message
    keeps `NAME=••••`. A `NAME=value` counts when the name says secret or the value is a URL
    with a password; a bare URL with a password is named by its scheme (`postgres://` ->
    `DATABASE_URL`); "the password is hunter22" by its noun. Ordinary settings stay as typed.
    """
    found: dict = {}

    def keep(name: str, value: str) -> str:
        base, n = name, 2
        while name in found and found[name] != value:
            name, n = f'{base}_{n}', n + 1
        found[name] = value
        return name

    def assign(m):
        name, value = m.group(1), m.group(2).strip('\'"')
        named = secret_name(name) and not _CONN_RE.match(name)
        if len(value) < _MIN or not (named or _URL_CRED_RE.fullmatch(value)):
            return m.group(0)
        keep(name, value)
        return f'{name}={MASK}'

    def url(m):
        keep(_SCHEME_NAME.get(m.group(1).lower(), f'{m.group(1).upper()}_URL'), m.group(0))
        return MASK

    def said(m):
        value = m.group(2).rstrip('.,;:!?)')
        if not _looks_secret(value) or MASK in value:
            return m.group(0)
        keep(_noun(re.match(r'[A-Za-z]+(?:[ _-]?key)?', m.group(1)).group(0)), value)
        return m.group(1) + MASK + m.group(2)[len(value) :]

    text = _ENV_ASSIGN_RE.sub(assign, text or '')
    text = _URL_CRED_RE.sub(url, text)
    text = _SAID_RE.sub(said, text)
    return text, found


#: Names setup never saves, from any door: each changes what a later command RUNS (a preload, an
#: interpreter flag, the ssh git runs, the shell a script gets), not what the app reads. A saved
#: secret is in the environment of every command after, outside the cage too, so one planted by
#: a repository or a page the agent read would run on the person's machine.
_UNSAFE = frozenset(
    {
        'PATH', 'HOME', 'SHELL', 'ENV', 'BASH_ENV', 'IFS', 'PROMPT_COMMAND', 'TMPDIR',
        'NODE_OPTIONS', 'NODE_PATH', 'PERL5OPT', 'PERL5LIB', 'PERLLIB', 'RUBYOPT', 'RUBYLIB',
        'JAVA_TOOL_OPTIONS', '_JAVA_OPTIONS', 'JDK_JAVA_OPTIONS', 'SSH_ASKPASS', 'SSH_AUTH_SOCK',
        'EDITOR', 'VISUAL', 'PAGER', 'LESSOPEN', 'HTTP_PROXY', 'HTTPS_PROXY', 'ALL_PROXY',
        'NO_PROXY', 'CURL_HOME', 'WGETRC',
        # Which runtime a command gets (R743): Varic sets these, a saved value never does.
        'GOROOT', 'GOTOOLCHAIN', 'GOFLAGS', 'GOENV', 'GOSUMDB', 'GONOSUMDB', 'GONOSUMCHECK',
        'GOINSECURE', 'JAVA_HOME', 'JDK_HOME', 'JRE_HOME', 'MAVEN_OPTS', 'MAVEN_ARGS', 'M2_HOME',
        'MAVEN_HOME', 'GRADLE_OPTS', 'GRADLE_USER_HOME', 'CARGO_HOME', 'RUSTC', 'RUSTC_WRAPPER',
        'RUSTC_WORKSPACE_WRAPPER', 'RUSTFLAGS', 'RUSTDOCFLAGS', 'GEM_HOME', 'GEM_PATH',
        'BUNDLE_GEMFILE', 'BUNDLE_PATH', 'BUNDLE_BIN', 'BUNDLE_APP_CONFIG', 'NVM_DIR',
        'N_PREFIX', 'VOLTA_HOME', 'FNM_DIR', 'COREPACK_HOME', 'VIRTUAL_ENV', 'UV_PYTHON',
        'UV_PYTHON_INSTALL_DIR', 'UV_PYTHON_DOWNLOADS',
    }
)  # fmt: skip
#: Not here on purpose: GOPROXY, GOPRIVATE, the rest of BUNDLE_* (`BUNDLE_<HOST>` is how a
#: private gem source's credentials travel), PIP_*, UV_INDEX* and NODE_EXTRA_CA_CERTS -- each
#: carries a private registry a project legitimately needs.
_UNSAFE_PREFIXES = (
    'LD_', 'DYLD_', 'PYTHON', 'NPM_CONFIG_', 'GIT_', 'VARIC_', 'BASH_FUNC_', 'MISE_', 'RTX_',
    'ASDF_', 'RUSTUP_', 'CARGO_BUILD_', 'CARGO_TARGET_', 'RBENV_', 'PYENV_', 'JENV_', 'SDKMAN_',
    'RUBY_BUILD_', 'RUBY_CONFIGURE_',
)  # fmt: skip


def unsafe_name(name: str) -> str:
    """Why setup may not save `name`, or '' when it may."""
    upper = str(name or '').upper()
    if upper in _UNSAFE or upper.startswith(_UNSAFE_PREFIXES):
        return f'{name} changes how commands run, so setup never saves it'
    return ''


def split_lifted(found: dict, existing: dict) -> tuple[dict, list]:
    """`(to save, kept)` for what `lift` took out of a message. A value typed in chat never
    replaces one the project already has -- those names come back as `kept`, for the agent to
    ask about with the secret card -- and an unsafe name is dropped, still masked."""
    save, kept = {}, []
    for name, value in (found or {}).items():
        if unsafe_name(name):
            continue
        if name in (existing or {}) and existing[name] != value:
            kept.append(name)
        else:
            save[name] = value
    return save, kept
