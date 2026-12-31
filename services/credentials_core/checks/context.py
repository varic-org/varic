"""One run's shared state, and the only way a check talks to the server.

`call()` / `stream()` wrap `bounded` / `bounded_sse`: they time the request, turn every
transport failure into a typed outcome (never an exception message — httpx quotes the
request, and the request carries the key), and build the evidence a row shows, redacted.
No check dials httpx itself; `test_urlguard` holds every module here to the one normaliser.

TIMING (spec §2.1): the first inference request may take up to 5 minutes (it loads the
model), every later one up to 2, and the whole run is `serverprobe.TOTAL_BUDGET_S`.
"""

import contextvars
import threading
import time
from typing import NamedTuple
from urllib.parse import urlsplit

from llm_core import budget as _budget

from .. import bounded, bounded_sse, serverprobe, urlguard
from . import redact, wireshape
from .result import (
    FAILED,
    INCONCLUSIVE,
    NO_ANSWER_IN_TIME,
    NOT_A_REPLY,
    OUT_OF_ROOM,
    SERVER_ERROR,
    UNREACHED,
)

FIRST_S = 300
LATER_S = 120
#: A string longer than this in a sent payload is shown by its size, not its text.
LONG = 1200
CAP_TOKENS = 1500
#: How often a request in flight looks at the Stop flag (the flag read itself is throttled).
WATCH_S = 0.25
MAX_BACKOFF_S = 15
#: What the panel says while the server answers "wait" (E2).
LOADING = 'Your server is loading the model…'
BUSY = 'Your server kept answering "busy" or "loading" and never answered.'


class Stopped(Exception):
    """The person pressed Stop: the check in flight ends, the rest are not asked."""


class Exchange(NamedTuple):
    status: int | None
    reply: object  # wireshape.Reply | None
    #: None, or why there is no answer: 'timeout' / 'too_large' / 'transport'.
    error: str | None
    ms: int
    first_ms: int | None
    content_events: int
    ended: bool
    #: The server's own error message out of a JSON error body (capped, scrubbed), or ''.
    said: str
    detail: dict


class Ctx:
    def __init__(
        self, base_url, secret, *, private_ok, kit, model='', cancelled=None, until=None,
        on_wait=None,
    ):  # fmt: skip
        self.base_url = urlguard.canonical(base_url)
        self.secret = (secret or '').strip()
        self.private_ok = private_ok
        self.kit = kit
        self.requested_model = (model or '').strip()
        self.headers = serverprobe._headers(self.secret)
        #: For the GET routes a server publishes its window on: they belong to neither wire,
        #: so they keep both key headers after `headers` narrows to the wire's own.
        self.read_headers = self.headers
        self.until = until if until is not None else bounded.deadline(serverprobe.TOTAL_BUDGET_S)
        self.cancelled = cancelled or (lambda: False)
        #: Told what the run is waiting on ('' when nothing): the panel shows it (E2).
        self.on_wait = on_wait or (lambda note: None)
        #: The guard's judgement, made once by the engine before anything is dialled.
        self.refusal = None
        # Filled by the connect checks, read by every later one.
        self.connection = {}
        self.model = ''
        self.models = ()
        self.embedders = ()
        self.listed = False
        self.listing = None
        self.needs_model = False
        self.wire = ''
        self.window = None
        self.results = {}
        #: One entry per request the run made, counted where clients are opened (`bounded`).
        self.calls = []
        self.warm = False

    @property
    def chat(self):
        return self.wire == serverprobe.WIRE_CHAT

    def url(self, path):
        return urlguard.probe_url(self.base_url, path)

    def route(self):
        return self.url(serverprobe.CHAT_PATH if self.chat else serverprobe.MESSAGES_PATH)

    def payload(self, messages, **kw):
        return wireshape.payload(self.chat, self.model, messages, **kw)

    def budget(self, *prompt):
        """Production's output budget for this prompt, capped at the 1,500 the tool probe
        proved enough for a thinking model (spec §2.1)."""
        room, _ = _budget.budget_for(self.window, _budget.estimate(*prompt))
        return max(16, min(room, CAP_TOKENS))

    def spent(self):
        return time.monotonic() >= self.until

    def call(self, payload, *, url=None, headers=None, label='', watch=True):
        """One request. `watch=False` is for a caller in a pool thread: it read Stop itself
        before fanning out, and Stop's read must not run off the run's own thread."""
        return self._send(payload, url, headers, label, None, watch=watch)

    def stream(self, payload, *, url=None, headers=None, label='', stop_after=None):
        return self._send(payload, url, headers, label, stop_after, streamed=True)

    def watched(self, fn, watch=True):
        """`fn()` run so that Stop ends it mid-request (F5, G2): it runs on its own thread
        while this one reads the Stop flag; every client `bounded` opens in it is handed back
        (`bounded._ON_CLIENT`), so on Stop the open one is closed — which ends a read waiting
        on a silent server — and `Stopped` is raised here. The connect stage goes through
        this too.

        Closing the open client is not enough: the worker is a daemon nobody can kill, and it
        would go on opening new clients (the next listed model, the next capability GET) on a
        server a new run may already be testing. So once Stop is seen the hook refuses every
        client the worker opens after it — chained to an outer watcher's, for a nested one."""
        if not watch:
            return fn()
        box, clients, done, stopped = {}, [], threading.Event(), threading.Event()
        outer = bounded._ON_CLIENT.get()

        def hand_back(c):
            clients.append(c)
            if stopped.is_set():
                c.close()
                raise Stopped()
            if outer is not None:
                outer(c)

        def work():
            bounded._ON_CLIENT.set(hand_back)
            try:
                box['value'] = fn()
            except BaseException as exc:  # noqa: BLE001 — re-raised on the run's thread
                box['error'] = exc
            finally:
                done.set()

        threading.Thread(target=contextvars.copy_context().run, args=(work,), daemon=True).start()
        while not done.wait(WATCH_S):
            if self.cancelled():
                stopped.set()
                for c in list(clients):
                    c.close()
                raise Stopped()
        if 'error' in box:
            raise box['error']
        return box['value']

    def slice_until(self):
        """This request's deadline: 5 minutes for the first inference (it loads the model),
        2 after, never past the run's clock."""
        return min(self.until, time.monotonic() + (LATER_S if self.warm else FIRST_S))

    def _pause(self, seconds, until, watch=True):
        """Wait `seconds` (or until `until`), reading Stop as it goes."""
        end = min(until, time.monotonic() + seconds)
        while time.monotonic() < end:
            if watch and self.cancelled():
                raise Stopped()
            time.sleep(min(WATCH_S, max(0.0, end - time.monotonic())))

    def problem(self, ex, *, empty_ok=False):
        """`(status, reason)` for an exchange that produced no usable reply, else None.

        INCONCLUSIVE ONLY FOR A TIMEOUT (fix round 1, F2): a server that answered — with an
        error, an HTML page, a body that is not a reply, or nothing but spent budget — has
        told us what a real turn would get, and that is a failure, not a maybe."""
        if ex.error == 'timeout':
            return INCONCLUSIVE, NO_ANSWER_IN_TIME
        if ex.error == 'busy':
            return FAILED, BUSY
        if ex.error == 'too_large':
            return FAILED, NOT_A_REPLY
        if ex.error:
            return FAILED, UNREACHED
        if ex.status != 200:
            return FAILED, _said(SERVER_ERROR.format(code=ex.status), ex.said)
        if ex.reply is None:
            return FAILED, NOT_A_REPLY
        r = ex.reply
        if not empty_ok and r.exhausted and not r.text.strip() and not r.calls:
            return FAILED, OUT_OF_ROOM
        return None

    def _send(self, payload, url, headers, label, stop_after, streamed=False, watch=True):
        """One request — retried while the server says "wait" (E2): 503, 429, or a 5xx whose
        body says the model is loading. Retry-After is honoured, else 1, 2, 4… up to 15 s, all
        inside this request's deadline and Stop. It fails only if the server never stops
        saying wait."""
        if watch and self.cancelled():
            raise Stopped()
        url = url or self.route()
        headers = self.headers if headers is None else headers
        until = self.slice_until()
        start = time.monotonic()
        backoff = 1.0
        waited = False
        while True:
            got = self._once(payload, url, headers, until, stop_after, streamed, watch)
            if not _says_wait(got) or time.monotonic() >= until:
                break
            if watch:  # a pool-thread caller (`watch=False`) touches no run state
                self.on_wait(LOADING)
            waited = True
            self._pause(_retry_after(got['retry_after']) or backoff, until, watch)
            backoff = min(backoff * 2, MAX_BACKOFF_S)
            if time.monotonic() >= until - 0.05:
                break  # no time left to ask again: the last "wait" is the answer
        if _says_wait(got):
            got['error'] = 'busy'
        if waited and watch:
            self.on_wait('')
        status, reply, error, body, kind = (
            got['status'], got['reply'], got['error'], got['body'], got['kind']
        )  # fmt: skip
        ms = int((time.monotonic() - start) * 1000)
        if status is not None:
            self.warm = True
        said = _error_text(body, self.secret) if status not in (None, 200) else ''
        detail = {
            'label': label,
            'sent': f'POST {urlsplit(url).path}\n'
            + redact.excerpt(_display(payload), [self.secret]),
            'got': self._got(status, reply, error, body, kind, said, until - start),
            'status': status,
            'ms': ms,
            'first_ms': got['first'],
        }
        return Exchange(
            status, reply, error, ms, got['first'], got['content'], got['ended'], said, detail
        )

    def _once(self, payload, url, headers, until, stop_after, streamed, watch):
        import httpx

        got = dict(status=None, reply=None, error=None, first=None, content=0, ended=False,
                   body=b'', kind='', retry_after='')  # fmt: skip
        try:
            if streamed:
                s = self.watched(
                    lambda: bounded_sse.stream_post(
                        url, headers, payload, until, stop_after=stop_after
                    ),
                    watch,
                )
                got.update(status=s.status, body=s.body, kind=s.content_type,
                           retry_after=s.retry_after)  # fmt: skip
                got['first'] = None if s.first_s is None else int(s.first_s * 1000)
                if s.events:
                    got['reply'], got['content'], got['ended'] = wireshape.from_events(
                        s.events, self.chat_for(url)
                    )
            else:
                meta = {}
                got['status'], got['body'] = self.watched(
                    lambda: bounded.post(url, headers, payload, until, meta), watch
                )
                got.update(
                    kind=meta.get('content_type', ''), retry_after=meta.get('retry_after', '')
                )
            if got['body'] and got['status'] == 200:
                got['reply'] = wireshape.parse(bounded.loads(got['body']), self.chat_for(url))
        except (bounded.OutOfTime, httpx.TimeoutException):
            got['error'] = 'timeout'
        except bounded.TooLarge:
            got['error'] = 'too_large'
        except (httpx.HTTPError, httpx.InvalidURL):
            got['error'] = 'transport'
        return got

    def chat_for(self, url):
        """Pi's path is chat-shaped whatever this server's own wire is."""
        return self.chat or url.endswith('/chat/completions')

    def _got(self, status, reply, error, body, kind, said, waited):
        if error == 'busy':
            return f'HTTP {status}, again and again, for {int(waited)} s.'
        if error == 'timeout':
            return f'No answer within {int(waited)} s.'
        if error == 'too_large':
            return 'The answer was larger than Varic reads.'
        if error:
            return 'Could not reach your server.'
        head = f'HTTP {status}'
        if reply is not None:
            return head + '\n' + redact.excerpt(wireshape.shown(reply), [self.secret])
        if said:
            return f'{head}\n{said}'
        return f'{head}\nNot a model reply ({len(body):,} bytes, {kind or "no content type"})'


def _says_wait(got):
    status = got['status']
    if got['error'] or status is None:
        return False
    if status in (429, 503):
        return True
    return status >= 500 and b'loading' in (got['body'] or b'').lower()


def _retry_after(value):
    """Retry-After in seconds (the number form; a date form is ignored), capped at 30."""
    try:
        return min(max(float(value), 0.0), 30.0) if value else 0.0
    except ValueError:
        return 0.0


def _said(sentence, said):
    return f'{sentence} It said: “{said}”' if said else sentence


def _error_text(body, secret):
    parsed = bounded.loads(body) if body else None
    if not isinstance(parsed, dict):
        return ''
    err = parsed.get('error')
    for value in (
        err.get('message') if isinstance(err, dict) else err,
        parsed.get('detail'),
        parsed.get('message'),
    ):
        if isinstance(value, str) and value.strip():
            return redact.excerpt(value.strip(), [secret], cap=300)
    return ''


def _display(payload):
    """The payload as shown: tools by name only, and long strings by their size."""

    def short(v):
        if isinstance(v, str) and len(v) > LONG:
            return f'{v[:160]}… [about {len(v) // 4:,} tokens more]'
        if isinstance(v, dict):
            return {k: short(x) for k, x in v.items()}
        if isinstance(v, list):
            return [short(x) for x in v]
        return v

    shown = dict(payload)
    if 'tools' in shown:
        shown['tools'] = [
            t.get('name') or (t.get('function') or {}).get('name') for t in shown['tools']
        ]
    return short(shown)
