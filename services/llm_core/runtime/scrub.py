"""Redaction — what may cross the wire, what may reach the log file, and what may not
(split out of agent_sdk.py — file-size ratchet).

Four functions with FOUR different audiences, which is the whole point and the reason
they sit together:

  • `sanitize_error`    — the user and the wire. Default-redact; an error it is unsure
                          about becomes its type name.
  • `log_detail`        — the local log file. Keeps the reason, redacts token SHAPES.
  • `sanitize_authored` — our own message text with user-controlled values interpolated.
  • `scrub_text`        — arbitrary multi-line text (a traceback) on its way to stderr.

An agent's approval card is NOT scrubbed here: the person must read what they approve, so it
hides only that turn's exact keys and tokens (agents_core.gate).

`sanitize_error` doing double duty as the log formatter once cost a live diagnosis; the
docstrings below record which failure each rule came from. Re-exported from agent_sdk,
so every existing `from .llm.agent_sdk import sanitize_error` keeps resolving.
"""

import re

# Error types that originate from the bundled `claude` CLI subprocess — their
# str() can embed argv/env/stderr and therefore credential material. Anything of
# these types is reported by TYPE only, never by body. (Names, not imports, so
# this stays cheap and import-order independent.)
_CLI_SUBPROCESS_ERROR_TYPES = frozenset(
    {
        'CLINotFoundError',
        'CLIConnectionError',
        'CLIJSONDecodeError',
        'ProcessError',
        'ClaudeSDKError',
    }
)

# Token-shaped material: OAuth subscription tokens, API keys, bearer tokens, and
# long opaque secrets. Used to redact even non-CLI errors.
_TOKEN_RE = re.compile(
    r'(sk-ant-[A-Za-z0-9_\-]+'  # anthropic api key
    r'|sk-ant-oat[0-9]+-[A-Za-z0-9_\-]+'  # subscription oauth token
    r'|bearer\s+\S+'  # Authorization: Bearer ...
    r'|[A-Za-z0-9_\-]{40,})',  # any long opaque blob
    re.IGNORECASE,
)
_LEAKY_WORDS = (
    'oauth',
    'token',
    'sk-ant',
    'authorization',
    'bearer',
    'credential',
    'api_key',
    'apikey',
    '.enc',
    # R34 probe: short secrets (MY_DB_SECRET=hunter2pass) slip the
    # ≥40-char opaque-blob regex — the keyword pass must catch them.
    'secret',
    'password',
    'passwd',
)


def sanitize_error(exc: Exception) -> str:
    """Human message for an SDK error WITHOUT leaking token/credential material.

    Hygiene order (default-redact):
      1. Errors from the bundled CLI subprocess are reported by TYPE only — their
         body can embed argv/env/stderr (credential material).
      2. Any message containing token-shaped material or a credential keyword is
         reported by type only.
      3. Otherwise the short message is passed through.
    Mirrors the rulebook's "surface the type only" hygiene."""
    name = type(exc).__name__
    raw = ''
    try:
        raw = str(exc) or ''
    except Exception:
        raw = ''

    if name in _CLI_SUBPROCESS_ERROR_TYPES:
        return f'AI service error ({name})'

    lowered = raw.lower()
    if (
        len(raw) > 200
        or _TOKEN_RE.search(raw) is not None
        or any(w in lowered for w in _LEAKY_WORDS)
    ):
        return f'AI service error ({name})'
    return raw or f'AI service error ({name})'


# How much of an exception body a local log line carries before it is cut. Playwright
# errors run to a few hundred chars (message + "Call log:" tail); 2000 keeps the whole
# thing while refusing to let a pathological str() flood the file.
_LOG_DETAIL_LIMIT = 2000


def log_detail(exc: Exception, *, limit: int = _LOG_DETAIL_LIMIT) -> str:
    """FULL error detail for the LOCAL LOG FILE — the developer artifact on the user's
    own machine. NEVER for a user-facing frame, an SSE payload, an API response or
    anything else that crosses the wire: use `sanitize_error` for those.

    `sanitize_error` was doing double duty and it cost us a diagnosis. A
    `playwright.sync_api.Error` (the class is literally named `Error`) is long and
    multi-line, so it always trips the >200-char rule and the whole log line collapses to
    'AI service error (Error)' — the actual reason ("Timeout 30000ms exceeded.", "Target
    page, context or browser has been closed") is unrecoverable. The two audiences want
    opposite things, so they get two functions:

      • `sanitize_error` — the user/wire. Default-redact. Unchanged, pinned by tests.
      • `log_detail`     — this. Type + the real message, so the log can be read.

    It is NOT a raw dump. Token SHAPES (sk-ant keys, OAuth tokens, bearer headers, 40+
    char opaque blobs) are still replaced inline, exactly like `sanitize_authored`: local
    logs are shipped to us by the send-logs button, so a literal secret must not sit in
    one even though the surrounding prose is safe to keep. What it deliberately does NOT
    do is apply the leaky-word list — an error saying 'could not read credentials.json'
    is the diagnosis, and scrubbing the sentence over the word 'credential' is the exact
    behaviour that made this class of failure invisible.

    Pair it with `exc_info=True` at the call site: this is the greppable one-liner, the
    traceback is the stack."""
    name = type(exc).__name__
    try:
        raw = str(exc) or ''
    except Exception:  # noqa: BLE001 — a broken __str__ must not break the log call
        raw = ''
    if not raw:
        return name
    raw = _TOKEN_RE.sub('[redacted]', raw)
    if len(raw) > limit:
        raw = raw[:limit] + f'… [+{len(raw) - limit} chars]'
    return f'{name}: {raw}'


#: The one sentence every plane says when a project has no AI chosen: nothing runs on a vendor
#: nobody picked.
NO_AI = 'No AI chosen for this project — pick one in Settings → AI'


class AuthoredRefusal(RuntimeError):
    """An exception whose MESSAGE was written for the person reading it.

    The marker this module's four audiences were missing. `sanitize_error` and every
    "store the type only" rule (`jobstore.tracked`) exist because an arbitrary exception
    body can carry an argv, an env or a key — but some exceptions here are not arbitrary:
    `NoProjectCredential` names the connection to make, `AuthExpired` names the sign-in to
    renew, `PlannerUnavailable` says no model can be reached. Collapsing those to a type
    name tells the person nothing they can act on.

    `AuthExpired`'s docstring already asserted the convention -- "callers that already
    treat RuntimeError as 'our own authored, safe-to-show message'" -- but nothing carried
    it: a bare RuntimeError comes out of arbitrary library code too, so a caller could not
    tell the two apart without naming every type by hand. This is that assertion made into
    something isinstance can read.

    THE MESSAGE IS STILL NOT RAW. A caller shows or stores `sanitize_authored(str(exc))`,
    never `str(exc)`: an authored sentence can interpolate a user-controlled value, and a
    token SHAPE that somehow reached it is redacted inline either way.

    It is NOT a licence to widen. Subclass it only for a sentence a person is meant to read
    and act on -- one this repository wrote, with no vendor or subprocess body in it.
    """


def sanitize_authored(message: str) -> str:
    """Redact token-SHAPED material from a TRUSTED, human-authored message — e.g. a
    NodeFailure remedy line that interpolates a user-controlled PR head branch or
    repo name.

    Unlike sanitize_error this does NOT apply the leaky-word keyword list: an
    authored message is trusted (we wrote it), and a branch named 'fix/oauth-login'
    or a repo named 'o/secret-scanner' is not a secret — scrubbing the whole
    actionable remedy over an incidental keyword loses the fix. It STILL redacts
    high-entropy token SHAPES (sk-ant / bearer / 40+char opaque blob) inline, so a
    real token that somehow reached the string can't leak. Never collapses the
    message to a generic string — the human text survives."""
    return _TOKEN_RE.sub('[redacted]', message or '')


def scrub_text(text: str, shapes: re.Pattern = _TOKEN_RE) -> str:
    """Redact token/credential material from arbitrary multi-line text (e.g. a
    traceback) so it is safe to print to stderr. Two passes per line:
      1. Replace every match of `shapes` (default: every token shape) with [redacted].
      2. For a line that names a credential keyword AND looks like an assignment
         (key=value / Header: value), drop the value after the FIRST = or :.
    Defensive: never raises — returns '[scrub failed]' on any error rather than
    risk leaking the raw input."""
    try:
        out = []
        for line in text.split('\n'):
            line = shapes.sub('[redacted]', line)
            lowered = line.lower()
            if any(w in lowered for w in _LEAKY_WORDS):
                idx = min((i for i in (line.find('='), line.find(':')) if i != -1), default=-1)
                if idx != -1:
                    line = f'{line[: idx + 1]} [redacted]'
            out.append(line)
        return '\n'.join(out)
    except Exception:
        return '[scrub failed]'
