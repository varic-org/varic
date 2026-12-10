"""The runner's credential helpers: which secret reaches which CLI child, and how.

Moved out of `main.py` (shrink-only) with the one addition a box needs (R435): a runner the
box supervises is served job tokens in place of keys and `llm_base_urls`, and every child is
pointed at Varic's LLM proxy (`proxy_env`). `main` re-exports each name, so callers and tests
that say `main.apply_claude_auth` are unchanged.

No sibling imports: main loads it both flat and as `runner.creds`.
"""

import json
import re
import subprocess

from credentials_core.secret_shapes import SHAPE


class Refused(Exception):
    """The control plane refused this run's credentials in words (HTTP 409): the run is
    refused with that sentence, and never run on the runner's ambient credentials."""


def detail_of(resp) -> str:
    """The refusal's own sentence (`{"detail": …}`), else a plain one."""
    try:
        said = (resp.json() or {}).get('detail')
    except (ValueError, AttributeError):
        said = None
    return (
        said
        if isinstance(said, str) and said.strip()
        else f'Credentials refused (HTTP {resp.status_code}).'
    )


#: Every credential value a claim handed this runner (`remember`), redacted by value: a
#: self-hosted server's key has no known shape.
KNOWN: set = set()


def remember(creds: dict | None) -> None:
    """Hold every secret value in `creds` for `redact`."""
    creds = creds or {}
    found = [creds.get(k) for k in ('anthropic_key', 'oauth_token', 'github_token', 'codex_auth')]
    found += (creds.get('provider_keys') or {}).values()
    found.append((creds.get('endpoint') or {}).get('token'))
    try:
        found += (json.loads(creds.get('codex_auth') or '{}').get('tokens') or {}).values()
    except (ValueError, AttributeError):
        pass
    KNOWN.update(s for s in found if isinstance(s, str) and len(s) >= 8)


def redact(text: str, values=()) -> str:
    """`text` without URL userinfo, any credential-shaped string, or any of `values` / KNOWN."""
    if not text:
        return text
    for secret in sorted(
        {*KNOWN, *(v for v in values if len(v or '') >= 8)}, key=len, reverse=True
    ):
        text = text.replace(secret, '***')
    text = re.sub(r'(https?://)[^@/\s]+@', r'\1***@', text)
    return SHAPE.sub('***', text)


def proxy_env(creds: dict | None) -> dict:
    """ANTHROPIC_BASE_URL / OPENAI_BASE_URL for a runner under a box, else nothing."""
    urls = (creds or {}).get('llm_base_urls') or {}
    names = {'anthropic': 'ANTHROPIC_BASE_URL', 'openai': 'OPENAI_BASE_URL'}
    return {names[v]: url for v, url in urls.items() if v in names and url}


def under_proxy(creds: dict | None, vendor: str) -> bool:
    """Whether `vendor`'s "key" here is a token good only at Varic's proxy (a box's job
    token, the desktop's team pass): then a CLI that cannot be pointed there is refused.
    Asked per stage, for the ONE vendor it spends — another vendor's routing (the team's
    Anthropic pass beside the project's own Google key) never refuses a Gemini stage."""
    return bool(((creds or {}).get('llm_base_urls') or {}).get(vendor))


def have_claude_auth(creds: dict) -> bool:
    """True when the creds carry a usable Claude credential for the DECLARED auth
    mode. auth_mode is STRICTLY authoritative (decided by the control plane
    upstream): subscription needs an oauth_token; api_key (default) needs an
    anthropic_key. A stray oauth_token does NOT make an api_key project ready."""
    if not creds:
        return False
    if (creds.get('auth_mode') or 'api_key') == 'subscription':
        return bool(creds.get('oauth_token'))
    return bool(creds.get('anthropic_key'))


def drop_operator_keys(environ, table) -> None:
    """R577: the runner's own environment never holds a key a job may spend. Every vendor
    credential the coding CLIs read (`table`: main's `_VENDOR_AGENT_ENV`) is removed at start;
    a job's key comes from its claim, or the job is refused."""
    for names in table.values():
        for name in names:
            environ.pop(name, None)


def apply_claude_auth(env: dict, creds: dict | None) -> dict:
    """Inject the right Claude credential into a `claude -p` child env, IN PLACE.
    auth_mode (decided upstream: the project's stored `model_access` on the Django backend,
    derived from execution_mode on the orchestrator) is STRICTLY authoritative —
    ONE helper for all 3 injection sites so the precedence rule lives in one place:

    - subscription (auth_mode=='subscription'): set CLAUDE_CODE_OAUTH_TOKEN when a
        token is present (else ambient), and ALWAYS pop ANTHROPIC_API_KEY (the api
        key takes precedence if both are set, so it must be absent in this mode).
        A stray anthropic_key in subscription creds is IGNORED. The backend never sends
        an Anthropic proxy address beside a subscription (`runner_host`): a sign-in is
        spent at Anthropic, and the proxy cannot read it.
    - api_key (default; v1 control planes that send no auth_mode): set
        ANTHROPIC_API_KEY; never set the OAuth var. A stray oauth_token is IGNORED.
    - mode-correct credential absent → leave both unset (ambient / "needs auth").

    Never logs the secret. Returns `env` for convenience."""
    creds = creds or {}
    auth_mode = creds.get('auth_mode') or 'api_key'
    if auth_mode == 'subscription':
        env.pop('ANTHROPIC_API_KEY', None)
        oauth_token = creds.get('oauth_token') or ''
        if oauth_token:
            env['CLAUDE_CODE_OAUTH_TOKEN'] = oauth_token
    else:
        api_key = creds.get('anthropic_key') or ''
        if api_key:
            env['ANTHROPIC_API_KEY'] = api_key
        env.update(proxy_env(creds))
    return env


def openai_key_from(creds: dict | None) -> str:
    """The project's OpenAI API key, from the per-provider map the control plane
    sends. This is the CLOUD path (D2: cloud is always an API key)."""
    creds = creds or {}
    keys = creds.get('provider_keys') or {}
    return (keys.get('openai') or '').strip()


def provider_key_from(creds: dict | None, provider: str) -> str:
    """ONE named provider's API key out of the per-provider map.

    Deliberately single-provider: handing a CLI the whole map would put Moonshot's key
    inside the config of a run the user pinned to Google, on a CLI that will happily use
    whatever provider its config declares. The key that
    reaches the child is the one belonging to the model's OWN catalog row, and
    nothing else."""
    if not provider:
        return ''
    keys = (creds or {}).get('provider_keys') or {}
    return (keys.get(provider) or '').strip()


def codex_auth_from(creds: dict | None) -> str:
    """The whole `codex login` auth.json blob — the DESKTOP path (D2: desktop is a
    subscription). The orchestrator seals it per project and hands it over as
    `codex_auth`; we lay back down exactly the artifact the tool wants, with no
    conversion. Beats an API key when both are present: an explicit sign-in is a
    stronger statement of intent than a key that may just be left over."""
    return ((creds or {}).get('codex_auth') or '').strip()


def default_branch(data: dict | None, cwd: str | None = None) -> str:
    """The project's default branch as the backend sent it (learned from GitHub or the folder,
    `devtools.branch_truth`), else what the clone at `cwd` recorded as `origin/HEAD`."""
    name = str((data or {}).get('default_branch') or '')
    if name:
        return name
    try:
        said = subprocess.run(
            ['git', 'symbolic-ref', '-q', '--short', 'refs/remotes/origin/HEAD'],
            cwd=cwd, capture_output=True, text=True, timeout=10, check=False,
        ).stdout.strip()  # fmt: skip
    except (OSError, subprocess.SubprocessError):
        said = ''
    # Neither the backend nor a clone could say (no project branch, no clone yet): git's own
    # default name is the only guess left, and a clone with no such branch takes the remote's.
    return said.removeprefix('origin/') or 'main'
