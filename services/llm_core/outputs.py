"""`write_output` — the turn hands the person a FILE they can download
(GENERAL_CHAT_SPLIT_PLAN Phase 4, D3 — R412 proposal).

"Can you generate a file so they can download it" is answered by the store chat
attachments already use: the model calls `write_output(name, media_type, content)`, varic
keeps the bytes beside the assistant message, and the transcript carries a download
reference that survives a reload. No new transport, no Electron save dialog (D3a): the
serve route answers `Content-Disposition: attachment`, which browser and Electron both
turn into a Save prompt.

PLANE-NEUTRAL, AND IT WRITES NOTHING ITSELF. The two planes keep bytes in different
places — the desktop under the orchestrator's db dir, the cloud under
`settings.CHAT_ATTACHMENTS_ROOT` on the box — and both are stamped to a message row that
does not exist yet while the model is still talking. So this file VALIDATES and BUFFERS,
and the turn's own code persists what it buffered once the assistant message is written
(`orchestrator.chat_attach.persist_turn_output`, `devtools.chat_output.persist_turn_output`).

NOTHING RAISES. Every refusal is a SENTENCE the model reads, for the same reason
`integrations.database.chat_tool` gives one: an exception here is a dead turn where a
too-large file should have been one more round with a smaller one. A silent truncation
would be worse than either — the person would download a file that claims to be the
answer and is missing its tail.

AND NOTHING VANISHES. A file the model wrote and the store then refused is reported in
the turn's account (`llm_core.sources.facts.account`'s `files`), with the reason, because
a download that was promised in prose and is not on screen is the one failure this
feature cannot have.

Tests: `llm_core/tests/test_write_output.py` (hermetic).
Run from services/:
    PYTHONPATH=. python3 -m unittest llm_core.tests.test_write_output -v
"""

import threading

from . import browser

#: The tool's name on every dialect — one spelling, read by five mounting sites.
NAME = 'write_output'

#: AT MOST THIS MANY BYTES in one file. It is the per-attachment cap a person can already
#: UPLOAD on the desktop plane (`orchestrator.chat.py::_MAX_ATTACHMENT_BYTES`), and it is
#: the same number deliberately: one store serves both directions, so the largest file the
#: surface will hold is one number rather than two that can drift. Nothing a model can emit
#: in one tool call comes close — a 5 MB argument would be most of a large context window —
#: which is exactly why the cap is about the STORE and not about the model.
MAX_BYTES = 5 * 1024 * 1024

#: How it is said to a person and to a model: MB, matching the upload refusal's wording
#: (`chat_input._ERRORS['attachment_too_large']`) so one cap is described one way.
MAX_MB = MAX_BYTES // (1024 * 1024)

#: AT MOST THIS MANY FILES from one turn — the count cap a turn's attachments already have
#: (`_MAX_ATTACHMENTS`). A turn that wants to hand back more than six files is a turn that
#: should hand back one archive, and the same number on both directions keeps the transcript
#: row count bounded by something a reader can scan.
MAX_FILES = 6

#: The longest name kept. Beyond this a filename stops being read and starts being a
#: `Content-Disposition` header nobody can parse; the cloud serve route already clips at
#: the same number (`api/attachments.py::_SAFE_FILENAME`).
_MAX_NAME = 120

#: THE TYPES THIS SURFACE WILL SERVE, beyond the `text/*` family. Every one of them is TEXT
#: on the wire — the honest limit of a tool whose `content` argument is a string — with ONE
#: exception: `application/pdf`, whose bytes this file never receives and instead RENDERS,
#: from the HTML the model wrote, through `llm_core.browser` (Phase 4C). The serve route
#: hands every one of them back as `application/octet-stream` with
#: `Content-Disposition: attachment`, so none renders in the app's own origin (the
#: stored-XSS rule `api/attachments.py` states).
_ALSO_SERVED = frozenset(
    {
        'application/json',
        'application/xml',
        'application/javascript',
        'application/sql',
        'application/x-ndjson',
        'application/x-yaml',
        'application/pdf',
    }
)

#: What the model is offered when it asks for something this tool cannot make. NAMED
#: SHAPES, not "unsupported": the model picked `application/pdf` because the person said
#: "pdf", and a refusal that does not say what IS available ends the turn in an apology
#: instead of a markdown file.
_SHAPES = 'CSV, JSON, Markdown, HTML, plain text, or any other text/* type'

#: PDF IS THE ONE TYPE THE MODEL DOES NOT WRITE THE BYTES OF. It asks for
#: `application/pdf` and sends HTML; varic renders it in a browser that can reach neither
#: the network nor the disk (`llm_core.browser`) and stores the RENDERED bytes. Said here
#: because it is the one place the tool's contract is not "content is the file".
_PDF = 'application/pdf'

#: What a caller holding no per-turn buffer is answered. Reaching this is a wiring defect
#: on that one dialect, so the model reads a sentence and the answer stays honest rather
#: than a file being "stored" into nothing and promised to the person.
NO_TURN = 'This turn cannot write a file. Say so rather than describing one.'

SPEC = {
    'name': NAME,
    'description': (
        'Write a file for the person to DOWNLOAD, when they asked for one — a CSV of the '
        'rows you found, a Markdown report, a JSON export, a PDF. `content` is the whole '
        'file as text; `media_type` says what it is; `name` is the filename they will see. '
        'The file appears as a download beside your answer, so describe what is in it '
        'rather than pasting the contents into your reply as well. FOR A PDF, send '
        '`media_type: application/pdf` and write the page as HTML in `content` — varic '
        'renders it in a browser, so ordinary HTML and CSS lay it out (the page cannot '
        'load anything from the network, so put your styles in a `<style>` tag). At most '
        f'{MAX_MB} MB per file — for a PDF that is the RENDERED size — and {MAX_FILES} '
        f'files per answer. Other formats: {_SHAPES}.'
    ),
    'input_schema': {
        'type': 'object',
        'properties': {
            'name': {
                'type': 'string',
                'description': 'the filename the person will see, e.g. `users.csv`',
            },
            'media_type': {
                'type': 'string',
                'description': 'the file’s media type, e.g. `text/csv`',
            },
            'content': {
                'type': 'string',
                'description': 'the whole file as text — for a PDF, the page as HTML',
            },
        },
        'required': ['name', 'media_type', 'content'],
    },
}


def servable(media_type) -> bool:
    """Will this surface hand a file of this type back? `text/*`, plus the named few.

    Asked by the tool and by the store, so a type refused to the model cannot be a type
    the store would have taken, and the other way round.
    """
    kind = clean_type(media_type)
    return bool(kind) and (kind.startswith('text/') or kind in _ALSO_SERVED)


def clean_name(name) -> str:
    """The filename as it will be STORED and served — one path segment, clipped.

    A model writes `reports/2026/q3.csv` without meaning a directory, and the bytes go to
    a uuid on disk either way, so the only thing a separator can do here is end up in a
    `Content-Disposition` header. It is taken off rather than refused: the person asked for
    a file, and the last segment is the file they asked for.
    """
    text = str(name or '').strip().replace('\\', '/')
    return text.rsplit('/', 1)[-1].strip()[:_MAX_NAME]


def store_failure(exc) -> str:
    """Why a file could not be stored, as the PERSON reads it in the account — ONE wording
    on both planes, because the two stores fail in the same ways and a reader comparing
    them should not have to learn two vocabularies.

    NAMED BY WHAT WENT WRONG, NEVER BY WHERE. An `OSError`'s own text carries the absolute
    path it tried to write, which on the cloud plane is the box's mount point and on the
    desktop is the person's home directory; `strerror` is the half that is about the
    failure ("No space left on device") and the rest is about us. A `ValueError` is already
    a sentence written for this reader (the servable-type refusal), so it passes through.
    """
    if isinstance(exc, ValueError):
        return str(exc)
    reason = getattr(exc, 'strerror', '') or ''
    if reason:
        return f'could not be stored: {reason}'
    return f'could not be stored ({type(exc).__name__})'


class Outputs:
    """ONE turn's files: what it may write, what it wrote, and what was refused.

    The object every dialect is handed, exactly as `SourcesRuntime` is for the catalog and
    `Databases` is for the database tool. It exists because the bytes are ready before the
    message row they belong to: the tool validates and buffers here, and the turn stores
    what it buffered once the assistant message exists.
    """

    def __init__(self):
        self._pending = []  # (name, media_type, bytes) validated, not yet stored
        self._stored = []  # the refs the store handed back, in write order
        self._failed = []  # {'name', 'error'} — refused by the store, after the turn
        self._protocol = None
        # A dialect may run `write` on worker threads (the Claude body hops off the SDK's
        # loop to render), so the cap check and the append it guards are one step.
        self._lock = threading.Lock()

    def any(self) -> bool:
        """Always true: writing a file is a property of the chat surface, not of a
        connection. The method exists so every mounting site asks its per-turn object the
        same question the other two answer."""
        return True

    def spec(self):
        return SPEC

    def run(self, args):
        """`(text, is_error)` for one call, in the shape every dialect's dispatcher wants."""
        args = args if isinstance(args, dict) else {}
        return self.write(args.get('name'), args.get('media_type'), args.get('content'))

    def write(self, name, media_type, content):
        """Validate and buffer one file. The return is what the MODEL reads."""
        with self._lock:
            return self._write(name, media_type, content)

    def _write(self, name, media_type, content):
        clean = clean_name(name)
        kind = clean_type(media_type)
        if not clean:
            return 'No filename — send the name the person should see in `name`.', True
        if not kind:
            return f'{clean}: no media type — send one in `media_type` ({_SHAPES}).', True
        if not servable(kind):
            return (
                f'{clean}: varic will not serve {kind}, so nothing was stored. This tool '
                f'writes text files: {_SHAPES}.',
                True,
            )
        data = _encoded(content)
        if not data:
            return f'{clean}: nothing to store — send the file’s text in `content`.', True
        if len(data) > MAX_BYTES:
            return (
                f'{clean}: that is {_mb(len(data))} and the cap is {MAX_MB} MB, so nothing '
                'was stored — it was NOT truncated. Write less (a summary, or the first '
                'rows) and say in your answer what you left out.',
                True,
            )
        if len(self._pending) >= MAX_FILES:
            return (
                f'{clean}: this answer already has {MAX_FILES} files, which is the most one '
                'answer can carry, so nothing was stored. Put the rest in one of them.',
                True,
            )
        # EVERY CHEAP REFUSAL FIRST. Rendering costs a browser launch, so a file that could
        # never be stored — wrong type, empty, past either cap — is answered before one starts.
        if kind == _PDF:
            return self._render(clean, data)
        self._pending.append((clean, kind, data))
        return self._ready(clean, kind, len(data))

    def _ready(self, clean, kind, size):
        return (
            f'{clean} is ready ({size} bytes, {kind}). The person gets it as a '
            'download beside your answer — tell them what is in it; do not paste the '
            'contents into your reply as well.',
            False,
        )

    def _render(self, clean, html):
        """The model asked for a PDF and sent HTML. Render it, or hand back the HTML and
        SAY SO (Phase 4C).

        The cap is re-checked on the RENDERED bytes because those are what the store holds:
        a page of HTML can render to a hundred megabytes, and the number in the refusal has
        to be the number that did not fit.
        """
        name = clean if clean.lower().endswith('.pdf') else f'{clean}.pdf'
        result = browser.render_pdf(html.decode('utf-8', 'replace'))
        if not result.ok:
            # NOT A DEAD TURN AND NOT A LIE: the person still gets the document, as the HTML
            # it actually is. `is_error` is true because the request was not met, and the
            # sentence closes the retry loop the flag would otherwise open.
            fallback = f'{clean[:-4] if clean.lower().endswith(".pdf") else clean}.html'[:_MAX_NAME]
            self._pending.append((fallback, 'text/html', html))
            return (
                f'{clean}: {result.error}. The page was stored as {fallback} instead — tell '
                'the person it is HTML, not a PDF, and that their browser will print it to '
                'one. Do not try again in this answer; nothing here can render a PDF.',
                True,
            )
        if len(result.data) > MAX_BYTES:
            return (
                f'{name}: the page rendered to {_mb(len(result.data))} and the cap is '
                f'{MAX_MB} MB, so nothing was stored — it was NOT truncated. Write a '
                'shorter page and say in your answer what you left out.',
                True,
            )
        self._pending.append((name[:_MAX_NAME], _PDF, result.data))
        return self._ready(name, _PDF, len(result.data))

    def pending(self):
        """The files waiting for a message row to be stamped to, in write order."""
        return list(self._pending)

    def note_stored(self, ref):
        self._stored.append(ref)

    def note_failed(self, name, error):
        """A file the store REFUSED after the turn — disk full, a row that would not write.

        Recorded rather than swallowed: the model has already told the person there is a
        file, so an account that says nothing turns a storage failure into a download link
        that is simply not there.
        """
        self._failed.append({'name': clean_name(name) or 'file', 'error': str(error)})

    def files(self):
        """The account's `files` — what the PERSON is told this turn wrote.

        Stored files carry the full attachment shape (`id`, `kind`, `media_type`, `name`,
        `size`, `url`), which is the same shape the transcript hands the renderer for an
        uploaded one; a failed file carries its name and the reason instead of a url,
        because there is nothing to download and saying so is the point.
        """
        return [*self._stored, *self._failed]

    def wrote_anything(self) -> bool:
        return bool(self._stored or self._failed)

    def note_protocol(self, name, reason, followed=True):
        """HOW this turn asked, when that was not the server's native tool-calling wire.

        The same member `SourcesRuntime` and `Databases` carry, and here for the same
        reason: a project with NO connection at all, chatting against a server with no tool
        wire, reaches `write_output` only through the prompted protocol — and the person
        holding the file it produced is owed the same line about how that turn was driven.
        """
        self._protocol = {'name': name, 'reason': reason, 'followed': bool(followed)}

    def protocol(self):
        return self._protocol


# ── the parts ────────────────────────────────────────────────────────────────


def clean_type(media_type) -> str:
    """The bare type, lowercased, with any `; charset=…` parameter dropped. Public because
    both stores write it to their row and must write the same spelling the tool checked."""
    return str(media_type or '').split(';', 1)[0].strip().lower()


def _encoded(content) -> bytes:
    """The file's bytes. `content` is text by contract; a model that sends a number has
    still sent content, and `str()` is what it meant."""
    if isinstance(content, bytes | bytearray):
        return bytes(content)
    if content is None:
        return b''
    return str(content).encode('utf-8')


def _mb(size) -> str:
    return f'{size / (1024 * 1024):.1f} MB'
