"""What a check may show of a request or a reply: capped, printable, and with no secret in it.

A LEAF. Every excerpt in a run passes through `excerpt()`, and the inputs are only ever OUR
payload (never our headers) or fields parsed out of a model-reply-shaped body — a raw body
from the far end is never handed here, which is what keeps a cloud run from becoming a way
to read pages behind an address. This is the second line: whatever the model wrote back
(a server that echoes headers into its reply) is scrubbed of the key, its encodings, and
anything shaped like a credential.
"""

import base64
import html
import json
import re
from urllib.parse import quote

from .. import secret_shapes

CAP = 2000
CUT = '…(cut)'
HIDDEN = '[hidden]'

_KEY_NAMES = re.compile(r'key|token|secret|auth|password|cookie', re.I)
_SHAPES = secret_shapes.SHAPE
#: Any bearer value at all, however short — a header echoed into a reply is never shown.
_BEARER = re.compile(r'(?i:bearer)\s+[^\s"\'\\,]{4,}')
_CONTROL = re.compile(r'[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]')


def excerpt(value, secrets=(), cap=CAP):
    """`value` (a str, or anything JSON-able) as display text, ≤ `cap` chars plus the marker."""
    # Scrubbed BEFORE it is dumped (F14): JSON escapes a key's `/` or `"` on the way out, and a
    # scrub of the dumped text would no longer find it. Then again after, for anything else.
    if isinstance(value, str):
        text = scrub(value, secrets)
    else:
        text = json.dumps(_masked(value, secrets), indent=1, default=str)
    text = scrub(text, secrets)
    return text if len(text) <= cap else text[:cap] + CUT


def scrub(text, secrets=()):
    text = _CONTROL.sub('', str(text))
    for secret in secrets:
        if not secret:
            continue
        if len(secret) < 4:
            # A key this short is hidden only where it stands alone (G7): replacing every
            # occurrence of "ab" would shred the text around it.
            alone = rf'(?<![\w-]){re.escape(secret)}(?![\w-])'
            text = re.sub(alone, HIDDEN, text)
            continue
        for form in sorted(_forms(secret), key=len, reverse=True):
            text = text.replace(form, HIDDEN)
    return _BEARER.sub(HIDDEN, _SHAPES.sub(HIDDEN, text))


def _forms(secret):
    encoded = base64.b64encode(secret.encode()).decode()
    escaped = json.dumps(secret)[1:-1]
    escaped_raw = json.dumps(secret, ensure_ascii=False)[1:-1]
    url = quote(secret, safe='')
    forms = {
        secret,
        secret.upper(),
        url,
        re.sub(r'%[0-9A-F]{2}', lambda m: m.group(0).lower(), url),
        encoded,
        encoded.rstrip('='),
        escaped,
        escaped_raw,
        escaped.replace('/', '\\/'),
        secret.replace('/', '\\/'),
        html.escape(secret),
        html.escape(secret, quote=False),
    }
    return {f for f in forms if f}


def _masked(value, secrets=()):
    if isinstance(value, dict):
        return {
            k: HIDDEN if _KEY_NAMES.search(str(k)) and isinstance(v, str) else _masked(v, secrets)
            for k, v in value.items()
        }
    if isinstance(value, (list, tuple)):
        return [_masked(v, secrets) for v in value]
    if isinstance(value, str):
        return scrub(value, secrets)
    return value


#: The whole run's evidence, both sides of every request: past this, excerpts are cut.
RUN_CAP = 16_000


def capped(rows):
    """`{id: row}` with the run's evidence cut to `RUN_CAP` characters overall, in seq order —
    the rows themselves (statuses, reasons) are never dropped."""
    left = RUN_CAP
    out = {}
    for key, row in sorted(rows.items(), key=lambda kv: kv[1].get('seq', 0)):
        kept = []
        for req in row.get('requests') or ():
            sent, got = str(req.get('sent', '')), str(req.get('got', ''))
            sent, left = _take(sent, left)
            got, left = _take(got, left)
            kept.append({**req, 'sent': sent, 'got': got})
        out[key] = {**row, 'requests': kept}
    return out


def _take(text, left):
    if len(text) <= left:
        return text, left - len(text)
    return (text[: max(left, 0)] + CUT if left > 0 else CUT), 0
