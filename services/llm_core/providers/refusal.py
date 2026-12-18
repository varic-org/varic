"""Which kind of refusal a vendor's answer is, and the sentence a person gets for it.

Lifted out of `base.py` (the file-size ceiling) and re-exported there: `base._refusal_class`,
`base._words` and `base.refusal_sentence` are still the addresses everything uses. What
this needs from `base` (`_who`, `_KEY_FIX`, `ANSWERED`) is read at call time, so a test
that patches `base` still reaches it.

Two readers: the HTTP wires, through `base._refuse_http`, and the runner, which reads the
same refusal off a model CLI's log line with no response behind it.
"""

import re

#: How much of the vendor's own sentence rides a refusal. Google's quota message runs to a
#: paragraph of metric names; the first two lines of it are the diagnosis.
_WORDS_CAP = 300

#: A 429 that names a limit of ZERO is not a rate limit: there is no quota to wait for.
_NO_QUOTA = ('insufficient_quota', 'billing_error', 'billing_not_active')
_DEAD_KEY = ('api_key_invalid', 'invalid_api_key', 'authentication_error')

#: Varic's relay refusing a job or a member's pass that has spent its cap (`boxlink.llm_proxy`).
#: It rides the error's `type` AND its message: the Claude CLI hands back only the message,
#: and reads the relay's 403 as a dead key.
SPEND_CAP = 'varic_spend_cap'


def spend_capped(*marks) -> bool:
    return any(SPEND_CAP in str(m or '').lower() for m in marks)


#: "For more information on this error, head to: <url>." -- a vendor's pointer to its docs.
#: Google leads its quota message with two of them, which is most of the cap spent before
#: the line that names the limit.
_SEE_ALSO = re.compile(r'[^.]*\bhead to: https?://\S+\s*')
_RETRY_IN = re.compile(r'retry in ((?:\d+(?:\.\d+)?[hms])+)', re.IGNORECASE)
_SPAN = re.compile(r'(\d+(?:\.\d+)?)([hms])')
_SPAN_S = {'h': 3600, 'm': 60, 's': 1}
_LIMIT_ZERO = re.compile(r'limit:\s*0\b', re.IGNORECASE)

#: A quota that names when it comes back. Up to this long is a rate limit a retry gets
#: through; longer is a quota that is used up until it resets (a per-day one says hours).
_RATE_RETRY_MAX_S = 300
#: Named per day, by the vendor's quota id or by the metric. Google's free-tier REQUEST
#: metric is the daily one whenever it comes without a retry time in seconds.
_PER_DAY = ('perday', 'per_day', 'per day', 'free_tier_requests')


#: Key shapes the long-blob rule is too short for: a Google key is 39 characters.
_KEY_SHAPES = re.compile(r'AIza[0-9A-Za-z_\-]{20,}|sk-[A-Za-z0-9_\-]{16,}')
#: A metric or model name: lowercase words joined by `_` or `-`. No key is spelled so.
_NAME = re.compile(r'[a-z]{1,15}(?:[_\-](?:[a-z]{1,15}|\d{1,8})){2,}')
_SENTENCE_END = re.compile(r'(?<=[.!?])\s+')
_RETRY_CLAUSE = re.compile(r'\s*(?:please\s+)?retry in (?:\d+(?:\.\d+)?[hms])+\.?', re.I)


def _redact(text):
    """Key shapes out, names kept. `scrub._TOKEN_RE` takes any run of 40 characters for a
    secret, which is what `generate_content_free_tier_input_token_count` is."""
    from ..runtime.scrub import _TOKEN_RE

    text = _KEY_SHAPES.sub('[redacted]', text)
    return _TOKEN_RE.sub(lambda m: m[0] if _NAME.fullmatch(m[0]) else '[redacted]', text)


def _sentences(message):
    """The vendor's message as one line of sentences: one per line or bullet, none said
    twice, a full stop between two the vendor only separated by a line break."""
    seen = []
    for line in message.splitlines():
        line = ' '.join(_SEE_ALSO.sub('', line).split()).lstrip('*-• ').strip()
        for sentence in _SENTENCE_END.split(line) if line else ():
            if sentence.rstrip('.') not in (said.rstrip('.') for said in seen):
                seen.append(sentence)
    return ' '.join(s if s[-1] in '.!?:;,' or s is seen[-1] else s + '.' for s in seen)


def fit_words(words, cap):
    """`words` in `cap` characters without cutting a sentence in two: the leading
    sentences go first (a quota message names the limit last), and one sentence that is
    still too long ends at a clause, with the only ellipsis."""
    if len(words) <= cap:
        return words
    parts = _SENTENCE_END.split(words)
    while len(parts) > 1 and len(' '.join(parts)) > cap:
        parts.pop(0)
    kept = ' '.join(parts)
    if len(kept) <= cap:
        return kept
    cut = max(kept.rfind(', ', 0, cap), kept.rfind('; ', 0, cap))
    if cut < cap // 3:
        cut = kept.rfind(' ', 0, cap)
    return kept[: cut if cut > 0 else cap].rstrip(' ,;:') + '…'


def _words(resp, error, timed=False):
    """The vendor's own message, safe to show: whole sentences, each said once, the key
    this request spent and any key shape redacted, capped. `resp` is None for a sentence
    with no response behind it (a model CLI's log line). `timed` leaves out the vendor's
    "retry in 3h33m47.7s": the caller's own sentence says when, or that waiting is no use."""
    text = str(error.get('message') or '')
    if timed:
        text = _RETRY_CLAUSE.sub('', text)
    text = _sentences(text)
    try:
        sent = resp.request.headers if resp is not None else {}
    except RuntimeError:
        sent = {}
    for header in ('authorization', 'x-api-key', 'x-goog-api-key'):
        secret = str(sent.get(header) or '').removeprefix('Bearer ').strip()
        if secret:
            text = text.replace(secret, '[redacted]')
    return fit_words(_redact(text), _WORDS_CAP)


def _about(seconds):
    """A wait a person reads: "42 s", "12 min", "3 h 34 min"."""
    if seconds < 90:
        return f'{max(1, round(seconds))} s'
    hours, minutes = divmod(round(seconds / 60), 60)
    if not hours:
        return f'{minutes} min'
    return f'{hours} h {minutes} min' if minutes else f'{hours} h'


def _retry_seconds(error):
    """How long the vendor says to wait, in seconds, or None when it does not say: the
    `retryDelay` of a RetryInfo detail, else "retry in 5h13m12.5s" in the message."""
    spans = [
        str(d.get('retryDelay') or '')
        for d in error.get('details') or []
        if isinstance(d, dict) and d.get('retryDelay')
    ]
    said = _RETRY_IN.search(str(error.get('message') or ''))
    if said:
        spans.append(said.group(1))
    for span in spans:
        parts = _SPAN.findall(span.lower())
        if parts:
            return sum(float(n) * _SPAN_S[unit] for n, unit in parts)
    return None


def _refusal_class(code, error):
    """spend_cap / auth / permission / quota / spent / rate / server / '' — from the status and the
    vendor's own classification. The vendor's word wins where it is more specific than the
    status: a dead Google key is a 400, and a key with no quota at all is a 429 like a real
    rate limit. So is a quota that is used up for the day (`spent`): what tells it from a
    rate limit is how long the vendor says to wait, or that it names the quota per day.
    `code` is None for a sentence with no status (a model CLI's log line)."""
    details = [d for d in error.get('details') or [] if isinstance(d, dict)]
    marks = ' '.join(
        str(v).lower()
        for v in (error.get('type'), error.get('code'), error.get('status'))
        + tuple(d.get('reason') for d in details)
        if v
    )
    message = str(error.get('message') or '').lower()
    if spend_capped(marks, message):
        return 'spend_cap'
    if code == 401 or any(m in marks for m in _DEAD_KEY):
        return 'auth'
    if code == 402 or any(m in marks for m in _NO_QUOTA):
        return 'quota'
    if code == 403:
        return 'permission'
    if code == 429:
        if _LIMIT_ZERO.search(message):
            return 'quota'
        wait = _retry_seconds(error)
        if wait is not None:
            return 'spent' if wait > _RATE_RETRY_MAX_S else 'rate'
        named = message + ' '.join(
            str(v.get('quotaId') or '').lower()
            for d in details
            for v in d.get('violations') or []
            if isinstance(v, dict)
        )
        return 'spent' if any(m in named for m in _PER_DAY) else 'rate'
    return 'server' if (code or 0) >= 500 else ''


#: Statuses a resend gets past: the far end, or the upstream behind a gateway, overloaded or
#: failing for a moment (529 is Anthropic's "overloaded").
_BLIP_STATUS = (500, 502, 503, 504, 529)


def transient(code, kind):
    """A refusal a resend in a few seconds may not meet: a brief overload or a rate limit."""
    return code in _BLIP_STATUS or kind == 'rate'


def unreachable(provider, exc):
    """`UNREACHABLE`, a `Blip` when the connection dropped after the request went out."""
    import httpx

    from . import base

    dropped = isinstance(exc, (httpx.RemoteProtocolError, httpx.ReadError, httpx.WriteError))
    said = base.UNREACHABLE.format(who=base._who(provider), name=type(exc).__name__)
    return (base.Blip if dropped else base.VendorRefused)(provider, said)


def _answered(provider, code) -> str:
    """The sentence for a status no class names. Keyed on whose server it is (the registry's
    capability, never the provider's name): only the user's own has a log they can read."""
    from . import base, target

    if target.is_per_project(provider):
        return base.ANSWERED
    return base.REFUSED_REQUEST if code and 400 <= code < 500 else base.ANSWERED_HOSTED


def refusal_sentence(provider, code, error, resp=None):
    """`(class, sentence)` for a vendor's refusal: the class decides the advice, and the
    vendor's own sentence is appended to every one. Every sentence goes through `_who` (D5).

    Shared by the HTTP wires (`_refuse_http`) and by the runner, which reads the same
    refusal off a model CLI's log with no response and sometimes no status (`code` None)."""
    from . import base

    who = base._who(provider)
    status = f' ({code})' if code else ''
    kind = _refusal_class(code, error)
    wait, timed = _retry_seconds(error), False
    if kind == 'spend_cap':
        return kind, base._SDK_REFUSALS[kind]
    if kind == 'auth':
        fix = base._KEY_FIX.get(provider)
        said = (
            f'{who} rejected the key it was given{status} — {fix}'
            if fix
            else f'{who} rejected this credential{status} — '
            f'reconnect the {who} key for this project and retry.'
        )
    elif kind == 'permission':
        said = (
            f'{who} accepted the key but refused this request{status} — the account or '
            'project behind the key is not allowed to do this. Entering the same key again '
            'will not help.'
        )
    elif kind == 'quota' and _LIMIT_ZERO.search(str(error.get('message') or '')):
        # The plan has none of this model at all. The vendor still names a retry time,
        # which would only bring back the same zero, so it is not repeated.
        timed = True
        said = (
            f'{who} says this key has no quota for this{status} — its plan does not include '
            'this model (limit 0). Retrying will not help.'
        )
    elif kind == 'quota':
        said = (
            f'{who} says this key has no quota for this{status} — check the plan and billing '
            'of the account behind the key. Retrying will not help.'
        )
    elif kind == 'spent':
        timed = wait is not None
        back = f'in about {_about(wait)}' if timed else 'when the quota resets'
        said = (
            f'{who} says this key’s quota is used up{status} — it comes back {back}, or on '
            'a bigger plan. Retrying before it resets will not help.'
        )
    elif kind == 'rate':
        timed = wait is not None
        said = f'{who} is rate-limiting this key — retry shortly' + (
            f' (in about {_about(wait)}).' if timed else '.'
        )
    else:
        said = _answered(provider, code).format(who=who, code=code)
    words = _words(resp, error, timed)
    if words:
        said = f'{said} In {who}’s words: “{words}”'
    return kind, said
