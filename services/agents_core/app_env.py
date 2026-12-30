"""The project's own variables (Settings › Environment) in a workstream's turn: its commands
start and test the app with what setup started it with. They sit beside the harness's own
environment, so a name that would steer the harness, git, the container CLI or the loader
instead of the app is left out, and said."""

from setup_core import redact

STEERS = ('ANTHROPIC_', 'CLAUDE', 'CODEX_', 'PI_', 'MCP_', 'VARIC_', 'NODE_', 'GIT_', 'SSH_',
          'BASH_', 'DOCKER_', 'LD_', 'DYLD_', 'SSL_CERT_', 'XDG_')  # fmt: skip
OWN = frozenset({
    'PATH', 'HOME', 'USER', 'SHELL', 'ENV', 'TERM', 'TMPDIR', 'TEMP', 'TMP', 'IS_SANDBOX', 'ZDOTDIR',
    'HTTP_PROXY', 'HTTPS_PROXY', 'ALL_PROXY', 'NO_PROXY', 'SYSTEMROOT', 'WINDIR', 'COMSPEC',
    'PATHEXT', 'USERPROFILE', 'APPDATA', 'LOCALAPPDATA',
})  # fmt: skip
#: Shorter than this a secret is not masked by value, as for a login's (`Login.secrets`).
SHORTEST = 8


def split(env, harness):
    """(the variables the turn's commands get, the names left out)."""
    kept, left = {}, []
    for name, value in (env or {}).items():
        upper = name.upper()
        steers = upper.startswith(STEERS) or upper in OWN
        if steers or (harness == 'codex' and upper == 'OPENAI_BASE_URL') or '\0' in value:
            left.append(name)
        else:
            kept[name] = value
    return kept, sorted(left)


def under(env, own):
    """`env` with every name the harness's own environment `own` holds taken out."""
    held = {k.upper() for k in own}
    return {k: v for k, v in (env or {}).items() if k.upper() not in held}


def secrets(env):
    """The values to mask in what the turn shows: those whose names say secret."""
    known = redact.Redactor()
    known.seed(env)
    return [v for v in known.known() if len(v) >= SHORTEST]


def brief(env):
    """What the agent is told: the names, never a value."""
    if not env:
        return ''
    return (
        "The project's environment variables are set for the commands you run, so its app and "
        f'tests can use them: {", ".join(sorted(env))}. Never print a value or write one to a file.'
    )


def said(env, left):
    """The timeline's line about them, by name."""
    parts = [
        env and f"Using the project's environment variables: {', '.join(sorted(env))}.",
        left and f'Left out, because they change how the agent itself runs: {", ".join(left)}.',
    ]
    return ' '.join(p for p in parts if p)
