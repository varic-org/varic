"""Subscription auth: the 401 that arrives AS the reply, and the env that carries it.

Split out of agent_sdk.py (500-line file-size ratchet). Holds `AuthExpired` + the
three re-login copy blocks, `detect_auth_failure` (the reply-body sniffer) with
`raise_if_auth_failure` / `reply_detail` (act on it, log it), `_sdk_env` (the
credential env handed to the CLI), `NoProjectCredential` / `_allow_ambient` (the
refusal to borrow the machine login), and `_kill_cli_subprocess`.

`_kill_cli_subprocess` is PATCHED by the suite as `agent_sdk._kill_cli_subprocess`.
Its callers inside agent_sdk.py read that module global and see the patch; the
caller in sdk_warm.py reaches it through `sdk` for the same reason.
"""

import logging
import os
import re

from ...budget import CEILING
from ...runtime.scrub import _TOKEN_RE, AuthoredRefusal

_log = logging.getLogger('orchestrator.agent_sdk')


# ── auth failure detection (the 401 that comes back AS the reply) ────────────
# The bundled CLI does NOT raise on an expired subscription token. It completes the
# turn and hands back the failure AS THE ASSISTANT TEXT:
#
#   "Failed to authenticate. API Error: 401 OAuth access token has expired.
#    Re-authenticate to continue."
#
# So every layer above treats it as a normal answer, and the FIRST thing to object is
# whatever tries to use the text — for the preview scan, `parse_json_reply`, which
# raised `ValueError: no JSON object in reply: Failed to authenticate…`. That reached
# the user as "AI service error (ValueError)" (the word 'oauth' in the body trips
# sanitize_error's leaky-word redaction), three layers from the actual cause, naming
# neither authentication nor a way to act on it. Live incident, 2026-07-28.
#
# The fix is to notice it HERE — in the one completion loop every caller shares — and
# raise a typed error the product can speak about, instead of letting a 401 masquerade
# as a malformed answer.


class AuthExpired(AuthoredRefusal):
    """The Claude credential this process runs on is no longer valid — an expired
    subscription OAuth token, a revoked/invalid key, or a signed-out CLI.

    An `AuthoredRefusal` (itself a RuntimeError) because its message IS the authored
    copy (AUTH_EXPIRED_MESSAGE) and carries no raw CLI text: a caller may show it and
    store it. A caller that misses the type still degrades correctly, which is why the
    base stays a RuntimeError. The raw reply goes to the local log only."""


# The ONE user-facing sentence for an expired/invalid sign-in. Single-sourced here
# (next to the detector) so the panel, the log line and any future surface cannot
# drift into three different half-truths.
#
# Three things it must do, all learned from the message it replaces:
#   1. NAME authentication — the old copy never did, so the user could not act.
#   2. NOT claim the app failed to boot — it booted fine; all 13 screens captured.
#   3. NOT promise that chat/plan/build still work — they ride the SAME credential,
#      so they are signed out too. Reassurance about features sharing the failed
#      credential is never true.
# Kept under 200 chars and free of token-shaped/leaky words so it survives
# sanitize_error verbatim if it is ever routed through it.
AUTH_EXPIRED_MESSAGE = (
    'Your Claude sign-in expired — open this project’s Claude access and hit '
    '“Reconnect Claude subscription”. Chat, plan and build use the same sign-in, '
    'so they are signed out too.'
)

# The codex twin of the copy above, raised by CodexRunner as the same AuthExpired
# type so every isinstance() branch (preview's no-retry, the friendly panel)
# works unchanged. Separate constant because the ACTION differs — reconnecting
# Claude does nothing for a signed-out Codex project, and vice versa. Same
# rules: names the auth problem, promises nothing that shares the failed
# sign-in, stays under 200 chars and free of token-shaped/leaky words.
AUTH_EXPIRED_MESSAGE_CODEX = (
    'Your ChatGPT/Codex sign-in expired — open this project’s Codex access and '
    'hit “Reconnect Codex”. Everything this project runs on Codex uses the same '
    'sign-in, so it is signed out too.'
)

# ── a REFUSAL versus an answer that MENTIONS one ─────────────────────────────
#
# THE DISCRIMINATOR: a signed-out CLI's reply IS the refusal, in its entirety. A real
# answer merely MENTIONS a 401. Length used to stand in for that and it is the wrong
# proxy — a free-floating `p.search()` under 600 chars said "signed out" for all of
# these, measured on a VALID credential:
#
#   len 228  "Your `/api/users` route is mounted on a plain `Router()` with no `auth=`,
#             so every request without a session cookie gets a **401 Unauthorized**
#             from ninja's default handler. Add `SessionAuth(csrf=False)` …"
#   len  66  "The login screen shows 401 Unauthorized when the token is missing."
#   len 323  a terse rulebook for a small JWT library, which legitimately says both
#            `re-authenticate` and `401` (the 1707-char full-template one was silent —
#            i.e. the belt fired on TERSENESS, not on evidence).
#
# This product's users discuss login screens, 401s and auth code constantly, so a
# signed-in user asking an ordinary question was told their sign-in had expired. That
# advice cannot help, so their next turn failed identically — the exact loop this belt
# exists to break, pointed at a credential that is fine.
#
# THREE GUARDS, none sufficient alone:
#   1. ANCHORING (here, and load-bearing) — the refusal is the whole reply, so it may
#      only match at the reply's HEAD. A match in the middle of a sentence is wrong on
#      EVERY path, which is why this is fixed in the SHARED detector rather than in an
#      agentic-only variant: `run_completion` is just as capable of returning a short
#      answer about a login screen as `run_turn` is.
#   2. tool_calls (`sdk_result.turn_result`, agentic path only) — a dead credential
#      makes ZERO tool calls, so >0 is near-proof it is live. It can only ever SUPPRESS
#      a raise, never cause one, so it stays out of this pure text detector.
#   3. the length bound below — KEPT. It is a cheap outer wall: the CLI's refusal is one
#      line, and nothing above 600 chars needs the head rule to be right.
_AUTH_REPLY_MAX_CHARS = 600

# What may legitimately sit in FRONT of a refusal. Deliberately tiny, and deliberately
# non-prose — everything here is a wrapper a program prints, not a sentence a person or
# a model writes:
#   • whitespace, a blockquote marker, the CLI's tool-result gutter char
#   • ONE error label: `Error: `, `API Error: `, `Auth error: ` — the CLI's own
#     `Failed to authenticate. API Error: 401 …` shape, minus its first sentence.
#   • ONE imperative lead-in the CLI itself prints: `Please re-authenticate…`
#
# What is NOT allowed is the thing that separates the two verified false positives from
# every real refusal: a SUBJECT. "The login screen shows 401 Unauthorized" and "Your
# `/api/users` route … gets a **401 Unauthorized**" are descriptions of someone else's
# app; a refusal has no subject because it is not describing anything. A generic
# `<short word>:` label was tried and rejected here — it would have re-admitted
# "Summary: 401 Unauthorized comes from ninja's default auth."
_AUTH_HEAD_RE = re.compile(
    r'\A[\s>⎿]*'
    r'(?:(?:(?:api|auth(?:entication)?)\s+)?error\s*:\s*)?'
    r'(?:please\s+)?',
    re.I,
)
_AUTH_FAILURE_PATTERNS = (
    re.compile(r'failed to authenticate', re.I),
    re.compile(r'authentication[_ ]error', re.I),
    re.compile(r're-?authenticate', re.I),
    re.compile(r'\boauth\b[^\n]{0,60}\bexpired\b', re.I),
    re.compile(r'\btoken\b[^\n]{0,24}\bexpired\b', re.I),
    re.compile(r'\b401\b[^\n]{0,60}(unauthorized|oauth|authenticat|token|api key)', re.I),
    re.compile(r'\binvalid (api key|bearer token|x-api-key)\b', re.I),
    # `run\s+` carries its own imperative lead-in rather than widening _AUTH_HEAD_RE:
    # a wrapper that ate a bare "run " would also eat it in front of prose.
    re.compile(r'(?:run\s+)?claude\s+(setup-token|login)\b', re.I),
    # OBSERVED LIVE 2026-08-01, and none of the patterns above matched it: the CLI answers a
    # signed-out session with the literal reply `Not logged in · Please run /login`. Every
    # pattern here was written from the OTHER phrasing ("Failed to authenticate. API Error: 401
    # OAuth access token has expired"), so this one sailed through as a normal answer, failed to
    # parse as JSON, and became "I'm not sure what you meant" — the third time that exact lie
    # has been shipped from this seam.
    #
    # Found by running the e2e against the real model for the first time. The fake could never
    # produce it, which is precisely why it survived.
    # THIS PATTERN IS WHERE ANCHORING WAS FIRST LEARNED, and it stayed local far too long.
    # `\bnot logged in\b` on its own matched "The user is not logged in to the dashboard yet,
    # so the banner shows" — a perfectly good answer ABOUT THE CUSTOMER'S OWN LOGIN PAGE,
    # which this product's users discuss constantly. Telling someone their session expired
    # because they asked about their sign-in screen is the same class of lie, pointed the
    # other way. So this one pattern was anchored by hand — and every OTHER pattern here was
    # left free-floating, which is exactly how a 66-char answer about a login screen came to
    # trip the `401` pattern instead. `detect_auth_failure` now anchors ALL of them, so the
    # `(?:\A|\n)\s*` this line used to carry is gone: it is the shared rule now, not a
    # special case one pattern remembered.
    re.compile(r'not logged in\b', re.I),
    re.compile(r'\brun\s+/login\b', re.I),
    # GOOGLE, and it is an API KEY rather than a sign-in: a rejected Gemini key comes back
    # as the literal sentence `API key not valid. Please pass a valid API key.` Measured
    # False here on 2026-09-02, with and without an `Error: ` label — every pattern above
    # was written from Anthropic's phrasing. Anchored like its siblings: it matches an
    # assistant REPLY at its head (test_vendor_auth_copy.GoogleReplyPlaneTest).
    re.compile(r'api key not valid\b', re.I),
)


def detect_auth_failure(text) -> bool:
    """True when `text` is the CLI reporting an auth failure rather than answering.

    PURE and directly unit-tested (no SDK, no subprocess) — the same shape as
    `evaluate_pretooluse`. Two things make it conservative, in this order:

    ANCHORED: a pattern counts only at the HEAD of the reply (optionally behind
    _AUTH_HEAD_RE's tiny program-printed wrapper) — never mid-sentence. The refusal IS
    the reply; an answer that mentions a 401 has said something before it got there.

    BOUNDED: a body over _AUTH_REPLY_MAX_CHARS is never a refusal, so a 40k-char twin
    reply that quotes a login screen's "401 Unauthorized" copy cannot be mis-classified
    however it is shaped.

    A caller holding evidence the credential is LIVE (tool calls were made) should not
    ask at all — see `sdk_result.turn_result`. That evidence is not text, so it is not
    this function's business."""
    try:
        body = (text or '').strip()
    except Exception:  # noqa: BLE001 — a detector may never take the call down
        return False
    if not body or len(body) > _AUTH_REPLY_MAX_CHARS:
        return False
    # BOTH heads, always: the wrapper may only ever ADD a place to look, never take one
    # away. Stripping alone would have broken `Authentication_error: …`, whose match
    # starts at char 0 and which an earlier, greedier wrapper swallowed whole.
    heads = (body, body[_AUTH_HEAD_RE.match(body).end() :])
    return any(p.match(h) for h in heads for p in _AUTH_FAILURE_PATTERNS)


# ── default runner: real Claude Agent SDK ────────────────────────────────────


def _kill_cli_subprocess(client) -> None:
    """Best-effort reap of the CLI subprocess under a ClaudeSDKClient whose
    disconnect() wedged. Reaches through SDK internals (client._transport._process);
    any shape mismatch degrades to a no-op — the daemon worker thread is abandoned
    either way, never waited on."""
    try:
        proc = getattr(getattr(client, '_transport', None), '_process', None)
        if proc is not None and getattr(proc, 'returncode', 0) is None:
            proc.kill()
    except Exception:  # noqa: BLE001 — teardown-of-teardown can only be best-effort
        pass


#: The orchestrator's own namespace, and NONE of it belongs in a model subprocess.
#: Every per-project secret the Electron host unseals arrives here — ANTHROPIC_KEYS,
#: OAUTH_TOKENS, GITHUB_TOKENS, CODEX_AUTH, PROVIDER_KEYS, APP_ENVS — as maps keyed by
#: project id, i.e. EVERY project's secrets, not this run's. `dict(os.environ)` handed
#: that whole pile to every Agent SDK child; the codex harness never had the bug because
#: it builds its child env from an allowlist (`CODEX_ENV_PASSTHROUGH`) and claude did not.
#: Filed as owed and paid here, because the endpoint
#: provider is about to put customer-owned server tokens into the same environment.
#: Stripping the whole prefix rather than a list of names is deliberate: the next
#: sealed secret will be added to the host, not to this file, and a denylist that has
#: to be remembered is the failure this repo keeps writing down.
#: NOT the allowlist L6 asks for — that is strictly stronger and still owed; this
#: closes the leak that exists today without risking the ambient env the CLI needs.
_SEALED_PREFIX = 'VARIC_ORCH_'

#: The sealed values that do NOT carry the prefix, which is the whole reason this second
#: constant exists: the namespace was never the complete set, and believing it was is how
#: this one survived the first pass. `VOICE_TOKEN` is injected into the orchestrator's env
#: by the desktop host (`apps/desktop/lib/spawnargs.js`), whose own comment classes it with
#: the sealed vars — *"Same handling class as VOICE_TOKEN: orchestrator only, stripped from
#: the runner"* — and which deletes it by hand for both runner children. The Agent SDK child
#: runs model-authored `bash` inside the user's repo, so it is the LAST process that should
#: hold a token the runner is not trusted with.
_SEALED_NAMES = frozenset({'VOICE_TOKEN'})


def _sealed(name) -> bool:
    """Whether this variable is the host's to hold and never a child's to see."""
    return name.startswith(_SEALED_PREFIX) or name in _SEALED_NAMES


class ApiKey(str):
    """A metered Anthropic API key travelling in `run_turn`'s one credential slot.

    `run_turn`'s signature is frozen and its slot is named `oauth_token`, because every
    orchestrator caller is subscription-auth. The CLOUD plane's setup capture runs the same
    agent on a Django worker with the project's API key (`credresolve.anthropic_key_for`),
    which the subscription path would have put in `CLAUDE_CODE_OAUTH_TOKEN` -- where the CLI
    rejects it -- after popping the one variable it does read. The TYPE says which it is, so
    `_sdk_env` needs no second argument and no prefix sniffing.

    `base_url` is set on a box, where the "key" is a job token good only at Varic's LLM
    proxy (R435): the CLI is pointed there with ANTHROPIC_BASE_URL. `config_dir` is a
    throwaway directory the caller owns and removes: the CLI's HOME and CLAUDE_CONFIG_DIR,
    so no login or session saved under the real HOME can reach it. `cli_path` is the CLI to
    run (a box's installer-pinned one); empty lets the SDK choose, which means its bundled copy.
    """

    def __new__(cls, key, base_url='', config_dir='', cli_path=''):
        obj = super().__new__(cls, key)
        obj.base_url = base_url
        obj.config_dir = config_dir
        obj.cli_path = cli_path
        return obj


class SubscriptionToken(str):
    """A Claude subscription token for a caller that must also say WHICH CLI runs and
    WHERE it keeps its state: the desktop backend's chat turn.

    A plain `str` token is every existing caller, unchanged. This one adds `ApiKey`'s two
    riders. `cli_path` is the CLI to run; empty means the `claude` on PATH (the SDK's
    bundled copy is dropped at install, so only the pinned one ships). `config_dir` is a
    throwaway directory the caller owns and removes, handed to the CLI as HOME and
    CLAUDE_CONFIG_DIR: with it the CLI finds no `~/.claude` (no user CLAUDE.md, settings,
    hooks, plugins or skills), no `~/.claude.json` (no user MCP servers) and no saved login -- the token in the slot is all it has.
    """

    def __new__(cls, token, config_dir='', cli_path=''):
        obj = super().__new__(cls, token)
        obj.config_dir = config_dir
        obj.cli_path = cli_path
        return obj


#: What the CLI child of an `ApiKey` run keeps of this process's environment. The Agent SDK
#: lays `options.env` OVER the parent's whole environment (`{**os.environ, **options.env}`
#: in its subprocess transport), so a variable cannot be left out -- only overridden. Every
#: other variable is therefore handed over EMPTY: an inherited Claude login or session
#: (`ANTHROPIC_AUTH_TOKEN`, `CLAUDE_CODE_OAUTH_TOKEN`, a `VARIC_*` secret) reaches the CLI as
#: nothing, and the key in the slot is the only credential it has. Shape of the runner's
#: `CLAUDE_ENV_PASSTHROUGH`.
_API_KEY_PASSTHROUGH = frozenset(
    {
        'PATH',
        'TMPDIR',
        'LANG',
        'LC_ALL',
        'SSL_CERT_FILE',
        'SSL_CERT_DIR',
        'NODE_EXTRA_CA_CERTS',
        'HTTP_PROXY',
        'HTTPS_PROXY',
        'NO_PROXY',
        'ALL_PROXY',
    }
)


#: The names the Agent SDK sets on every child it starts (`CLAUDE_CODE_ENTRYPOINT` to
#: `sdk-py`, `CLAUDE_AGENT_SDK_VERSION` to its own). They are the SDK's to set, so a builder
#: never hands them over: blanked, they would OVERRIDE the SDK's value with '' — measured
#: 2026-10-17 inside a Claude Code shell, where the parent exports `CLAUDE_CODE_ENTRYPOINT`
#: and the CLI was started with it empty.
_SDK_OWN = frozenset({'CLAUDE_CODE_ENTRYPOINT', 'CLAUDE_AGENT_SDK_VERSION'})


def _blanked_except(passthrough) -> dict:
    """This process's environment with every name outside `passthrough` blanked (never
    dropped: the SDK merges `{**os.environ, **options.env}`, so only '' overrides) — except
    the SDK's own names, which are left out so the SDK's defaults stand."""
    return {k: (v if k in passthrough else '') for k, v in os.environ.items() if k not in _SDK_OWN}


def _api_key_env(key: ApiKey) -> dict:
    env = _blanked_except(_API_KEY_PASSTHROUGH)
    env['ANTHROPIC_API_KEY'] = str(key)
    if key.base_url:
        env['ANTHROPIC_BASE_URL'] = key.base_url
    if key.config_dir:
        env['HOME'] = key.config_dir
        env['CLAUDE_CONFIG_DIR'] = os.path.join(key.config_dir, '.claude')
    elif 'HOME' in os.environ:
        env['HOME'] = os.environ['HOME']
    return env


def _sandboxed_env(token) -> dict:
    """A `SubscriptionToken` with a `config_dir`: `_api_key_env`'s allowlist, with the
    token where the key would be. Everything else this process holds -- another login, the
    desktop server's own secrets -- reaches the CLI as nothing."""
    env = _blanked_except(_API_KEY_PASSTHROUGH)
    env['CLAUDE_CODE_OAUTH_TOKEN'] = str(token)
    env['HOME'] = token.config_dir
    env['CLAUDE_CONFIG_DIR'] = os.path.join(token.config_dir, '.claude')
    return env


def _sdk_env(oauth_token=None, auth_mode='subscription') -> dict:
    """Build the env for the Agent SDK subprocess. auth_mode is STRICTLY
    authoritative (the orchestrator's local chat/extract/rulebook are always
    subscription-auth — Phases 2-4 removed the api-key path here entirely):

    - subscription (the only mode used today): ALWAYS pop ANTHROPIC_API_KEY so a
      stray ambient/exported api key can never take precedence over the
      subscription. Inject the PER-PROJECT token as CLAUDE_CODE_OAUTH_TOKEN when
      present; when absent, REFUSE with NoProjectCredential — a project runs on
      its own credential or not at all. The machine's ambient CLI login is a
      dev-only escape hatch behind VARIC_ALLOW_AMBIENT_AUTH=1 (tests that need
      it opt in explicitly and restore the caller's value).
    - api_key (not used by the orchestrator; kept for symmetry/safety): inherit
      os.environ with the sealed host variables BLANKED, never set the OAuth var, and
      set ANTHROPIC_API_KEY to the key handed over -- '' when none: a key in this
      process's environment is the operator's and never pays for a run (R577).

    Blanked, never dropped: the Agent SDK builds the child env as
    `{**os.environ, **options.env}`, so a name left out of the dict returned here comes
    back with its value. Only an explicit '' overrides it.
    - an `ApiKey` in the credential slot (the box's setup agent): THAT key as
      ANTHROPIC_API_KEY and everything outside `_API_KEY_PASSTHROUGH` blanked, so
      the box's own key and any ambient login can never pay for a project's run.

    Never log the token.

    Every branch caps the CLI's `max_tokens` at `budget.CEILING`, Varic's own loops' ceiling:
    left alone CLI 2.1.314 asks for 128,000 on Sonnet 5.5 and Opus 5.5 (measured 2026-12-18).
    The CLI keeps a thinking budget under it (`min(budget, max_tokens - 1)`)."""
    if isinstance(oauth_token, ApiKey):
        env = _api_key_env(oauth_token)
    elif getattr(oauth_token, 'config_dir', ''):
        env = _sandboxed_env(oauth_token)
    else:
        env = _ambient_env(oauth_token, auth_mode)
    env['CLAUDE_CODE_MAX_OUTPUT_TOKENS'] = str(CEILING)
    return env


def _ambient_env(oauth_token, auth_mode) -> dict:
    env = {k: ('' if _sealed(k) else v) for k, v in os.environ.items()}
    if auth_mode != 'subscription':
        env['ANTHROPIC_API_KEY'] = str(oauth_token or '')
    else:
        env['ANTHROPIC_API_KEY'] = ''
        if oauth_token:
            env['CLAUDE_CODE_OAUTH_TOKEN'] = str(oauth_token)
        elif not _allow_ambient():
            # AMBIENT: with no project token the bundled CLI falls through to
            # whatever THIS MACHINE is logged into. That is how a project with no
            # credentials at all still ran — on the developer's own Claude session,
            # silently. A project uses its OWN credential or it does not run; the
            # keychain path stays available, but only when explicitly asked for.
            raise NoProjectCredential(
                'this project has no Claude connection — connect one in the '
                "project, or set VARIC_ALLOW_AMBIENT_AUTH=1 to use this machine's "
                'own login (development only)'
            )
    return env


class NoProjectCredential(AuthoredRefusal):
    """The project has no credential for the model it is asking to run.

    Raised instead of quietly borrowing the machine's login: a broken project must
    look broken here, not only on a customer's machine where there is no ambient
    session to hide behind.

    An `AuthoredRefusal`: the message names the connection to make and the dev-only
    variable, which is the whole value of raising it by name. A caller that reports it
    as a type name has thrown that away and told the person nothing to do."""


def _allow_ambient() -> bool:
    """Dev-only escape hatch for the machine's own CLI login. Off unless asked."""
    return (os.environ.get('VARIC_ALLOW_AMBIENT_AUTH') or '').strip() in ('1', 'true', 'yes')


def reply_detail(text, limit: int = 300) -> str:
    """The LOCAL-LOG rendering of a raw model REPLY: token SHAPES redacted, the SENTENCE
    kept, cut to one greppable line.

    It exists because `log_detail` takes an EXCEPTION and prefixes `type(exc).__name__`,
    so handing it a `str` — which both `raise_if_auth_failure` call sites did — logged
    `completion answered with an auth failure: str: Failed to authenticate…`. A type
    name of 'str' is noise in the one diagnostic an incident is read from.

    Same policy as sdk_stream's inline version, and deliberately NOT `scrub_text`'s: the
    leaky-WORD list would cut this body at the first colon over the word 'token' and
    leave the log reading 'Failed to authenticate. API Error: [redacted]' — the
    reason-hiding that made this class of failure invisible in the first place."""
    return _TOKEN_RE.sub('[redacted]', (text or '')[:limit])


def raise_if_auth_failure(text, log_detail_fn=None, message=None) -> None:
    """Raise `AuthExpired` when `text` is the CLI reporting a dead credential.

    `message` is the VENDOR'S copy — `AUTH_EXPIRED_MESSAGE_CODEX` — and
    defaults to Claude's, which is what every pre-existing caller wants. It exists
    because all three constants raise the same type: a driver that raised the wrong
    one told a Codex user to reconnect a Claude subscription, and no `assertRaises`
    anywhere could see it.

    `detect_auth_failure` answers the question; this acts on it, so a caller needs one
    line instead of four and cannot get the copy or the logging half-right.

    The CLI does not RAISE on an expired or invalid token — it completes the turn and
    hands the 401 back AS the assistant text. Every consumer that forgets to sniff for
    that shows the user raw CLI prose instead of copy naming authentication. It has
    happened four times from this seam: twice in 2026-07/08 (see the module header),
    and again on 2026-08-21 when a freshly re-connected project ran a codebase scan and
    was told "Failed to authenticate. API Error: 401 OAuth access token is invalid." —
    accurate, and unactionable.

    The raw reply goes to the LOCAL log only; the raised message is authored copy.
    """
    if not detect_auth_failure(text):
        return
    # ALWAYS logged: a raise nobody can read the reason for is the gap this seam keeps
    # falling into. `log_detail_fn` stays an injection point for the suite (and for a
    # caller with a better renderer); `reply_detail` is the default because the argument
    # here is a REPLY, not an exception.
    _log.warning(
        'completion answered with an auth failure: %s', (log_detail_fn or reply_detail)(text)
    )
    raise AuthExpired(message or AUTH_EXPIRED_MESSAGE)
