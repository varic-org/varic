"""What an UPLOADED file becomes before it reaches a model — ONE answer, both planes.

Phase 5 of GENERAL_CHAT_SPLIT_PLAN ("uploads like any chat LLM"). Until this file the two
planes each decoded every non-image attachment as UTF-8 with `errors='replace'` and folded
the result into the prompt, so a PDF arrived as `%PDF-1.4` followed by a screenful of
U+FFFD and a workbook as the first bytes of a zip. This module decides, per KIND and per
DIALECT, what the model is actually handed:

  * **PDF** — the `claude` dialect gets a native `document` block (Anthropic reads the file
    itself, layout included). EVERY other dialect gets the extracted words as text. A PDF
    with NO TEXT LAYER yields a SENTENCE saying so: no OCR, and never silence.
  * **.xlsx** — text, one block per sheet, the sheet named, cells pipe-separated.
  * **.docx** — text: the paragraphs, then any table rows.
  * **anything else** — text when the bytes ARE text (they decode as UTF-8 and carry no
    NUL), because that is what every `.log`, `.csv` and `.py` upload has always been; a
    SENTENCE naming the file, its type and its size otherwise. Never raw bytes the model
    cannot read, and never a decode-with-replace dump.

FENCING — an upload is UNTRUSTED INPUT. Extracted text reaches a prompt, so:

  * every text block is wrapped in the marker `--- attached file: <name> ---`, the same
    fence the plain-text path has used since F12, and the NAME is sanitised (newlines,
    backticks and the marker's own dashes stripped) so a filename cannot forge a fence or
    a role header;
  * the extracted text is capped by the SAME middle-truncation the plain-text path uses
    (`truncate_middle`, this file, called with the caller's `_MAX_TEXT_ATTACHMENT_CHARS`) —
    a 400-page PDF cannot spend the turn's whole window;
  * nothing here interprets what it extracted. The words are data in a prompt; the system
    prompt is where instructions come from.

NOTHING RAISES AND NOTHING LOGS BYTES. A malformed file is a parser's exception, and a
parser's exception carries file content in its message often enough that none of it is
repeated: a failure becomes a sentence naming the file and the exception's TYPE. A missing
parsing library is the same shape — the three libraries are imported LAZILY, inside the
branch that needs them, exactly as `integrations/database/`'s drivers are, so a runtime
without them still boots and the file that needed one says which.

Dependencies (both planes' requirements.txt): `pypdf`, `openpyxl`, `python-docx`.

Tests: `orchestrator/tests/test_chat_attach_kinds.py`, `llm_core/tests/test_uploads.py`.
Run from services/:
    PYTHONPATH=. python3 -m unittest llm_core.tests.test_uploads -v
"""

import io
import os
import re

PDF_TYPE = 'application/pdf'
XLSX_TYPE = 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet'
DOCX_TYPE = 'application/vnd.openxmlformats-officedocument.wordprocessingml.document'

#: The dialect that reads a PDF itself. Every other one is handed extracted words.
NATIVE_PDF_DIALECT = 'claude'

#: A cell's characters, so one enormous TEXT cell cannot be the whole extraction.
_CELL = 200

#: A filename can say anything. Whatever reaches the fence line is one line, without the
#: characters a marker or a code fence is built from.
_UNSAFE_NAME = re.compile(r'[`\r\n]|-{3,}')


def truncate_middle(text: str, limit: int) -> str:
    """Head+tail keep, middle dropped with a marker — so a huge file still gives the model
    the start (context) and the end (the likely answer) without blowing the turn.

    THE ONE IMPLEMENTATION, and both planes' `_truncate_text_middle` is now this function:
    the cap on an EXTRACTED 400-page PDF has to be the cap on a pasted log, or "the text
    path's cap" stops being a thing anyone can point at.
    """
    if len(text) <= limit:
        return text
    head = text[: limit // 2]
    tail = text[-(limit // 2) :]
    dropped = len(text) - (len(head) + len(tail))
    return f'{head}\n\n...[truncated {dropped} chars]...\n\n{tail}'


def kind(name: str, media_type: str) -> str:
    """`'pdf' | 'xlsx' | 'docx' | 'other'` — what this upload is.

    TYPE OR EXTENSION, either one. Browsers disagree about the Office types (Safari sends
    `application/octet-stream` for a `.xlsx` dragged off a Mac), and a file the person can
    see is a spreadsheet must not become "an opaque blob" because of the header a picker
    guessed. `'other'` is not a verdict yet — `extract` still asks the bytes.
    """
    ext = os.path.splitext(str(name or ''))[1].lower()
    mt = str(media_type or '').split(';')[0].strip().lower()
    if mt == PDF_TYPE or ext == '.pdf':
        return 'pdf'
    if mt == XLSX_TYPE or ext == '.xlsx':
        return 'xlsx'
    if mt == DOCX_TYPE or ext == '.docx':
        return 'docx'
    return 'other'


def block(name, media_type, raw: bytes, data_b64: str, dialect: str, limit: int) -> dict:
    """ONE upload as ONE content block, in the shape this dialect can read.

    `data_b64` is the client's own base64 with any `data:` prefix already stripped — passed
    through rather than re-encoded so the native document block carries the exact bytes the
    person sent. `limit` is the caller's `_MAX_TEXT_ATTACHMENT_CHARS`.
    """
    what = kind(name, media_type)
    if what == 'pdf' and str(dialect or '') == NATIVE_PDF_DIALECT:
        return {
            'type': 'document',
            'source': {'type': 'base64', 'media_type': PDF_TYPE, 'data': data_b64},
        }
    text = truncate_middle(extract(what, name, raw, media_type), limit)
    return {'type': 'text', 'text': fence(name, text)}


def fence(name, body: str) -> str:
    """The marker one upload's text rides in. See this module's docstring: the name is
    sanitised here and nowhere else, because this is the only place it meets the prompt."""
    return f'--- attached file: {safe_name(name)} ---\n{body}'


def safe_name(name) -> str:
    return _UNSAFE_NAME.sub(' ', str(name or 'file')).strip()[:120] or 'file'


def extract(what: str, name, raw: bytes, media_type='') -> str:
    """The words in `raw`, or the sentence that says why there are none. Never raises."""
    if what == 'pdf':
        return _guarded(_pdf_text, 'PDF', 'pypdf', name, raw)
    if what == 'xlsx':
        return _guarded(_xlsx_text, 'spreadsheet', 'openpyxl', name, raw)
    if what == 'docx':
        return _guarded(_docx_text, 'Word document', 'python-docx', name, raw)
    return _plain(name, raw, media_type)


# ── the parts ────────────────────────────────────────────────────────────────


def _guarded(fn, noun: str, library: str, name, raw: bytes) -> str:
    """One parser call, with every way it can fail turned into a sentence.

    THE EXCEPTION'S MESSAGE IS NEVER REPEATED, only its type. A parser raises with the
    offending bytes in the message often enough — pypdf quotes the object it choked on,
    openpyxl the cell — that quoting it would put file content into a prompt and into a
    log under the heading of an error.
    """
    who = safe_name(name)
    try:
        text = fn(raw)
    except ImportError:
        return f'{who} could not be read: the {noun} reader ({library}) is not installed here.'
    except Exception as exc:  # noqa: BLE001 — the model reads the failure, the turn lives
        return (
            f'{who} is a {noun} that could not be read ({type(exc).__name__}) — it may be '
            'corrupt or password-protected. None of its contents are included.'
        )
    text = (text or '').strip()
    if text:
        return text
    if noun == 'PDF':
        return (
            f'{who} is a PDF with no text layer — its pages are images (a scan or a photo), '
            'so there are no words to extract and none were guessed. Ask for a version with '
            'selectable text, or for what it says.'
        )
    return f'{who} is an empty {noun} — it has no content to read.'


def _pdf_text(raw: bytes) -> str:
    from pypdf import PdfReader

    reader = PdfReader(io.BytesIO(raw))
    pages = []
    for number, page in enumerate(reader.pages, 1):
        text = (page.extract_text() or '').strip()
        if text:
            pages.append(f'[page {number}]\n{text}')
    return '\n\n'.join(pages)


def _xlsx_text(raw: bytes) -> str:
    from openpyxl import load_workbook

    # `data_only` so a formula cell reads as its last computed VALUE: the number the person
    # sees in Excel is the number they are asking about, and `=SUM(B2:B4)` is not it.
    book = load_workbook(io.BytesIO(raw), read_only=True, data_only=True)
    try:
        sheets = []
        for sheet in book.worksheets:
            rows = [
                ' | '.join(_cell(value) for value in values)
                for values in sheet.iter_rows(values_only=True)
                if any(value is not None and str(value).strip() for value in values)
            ]
            if rows:
                sheets.append('\n'.join([f'# sheet: {sheet.title}', *rows]))
        return '\n\n'.join(sheets)
    finally:
        book.close()


def _docx_text(raw: bytes) -> str:
    import docx

    document = docx.Document(io.BytesIO(raw))
    parts = [p.text.strip() for p in document.paragraphs if p.text.strip()]
    for table in document.tables:
        for row in table.rows:
            cells = [_cell(c.text) for c in row.cells]
            if any(cells):
                parts.append(' | '.join(cells))
    return '\n'.join(parts)


def _plain(name, raw: bytes, media_type) -> str:
    """Text when the bytes ARE text, a sentence when they are not.

    STRICT UTF-8, not `errors='replace'`. The replacement character is how a PDF used to
    reach a model looking like a corrupted log: 5 MB of U+FFFD that the model dutifully
    tried to read. A file that does not decode has nothing to fold in, so it is DESCRIBED
    — name, type, size — and its bytes stay on disk where the download link serves them.
    """
    if b'\x00' in raw:
        return _opaque(name, raw, media_type)
    try:
        return raw.decode('utf-8')
    except UnicodeDecodeError:
        return _opaque(name, raw, media_type)


def _opaque(name, raw: bytes, media_type) -> str:
    """NAME, TYPE AND SIZE — the three facts about a file nobody here can read, and the
    only three. They are what lets the model say "you sent me a 40 KB .sketch and I cannot
    open it" instead of describing bytes it hallucinated out of replacement characters."""
    described = str(media_type or '').split(';')[0].strip() or 'unknown type'
    return (
        f'{safe_name(name)} ({described}, {_size(len(raw))}) is not a file this surface can '
        'read as text, so none of its contents are included — only this line. Ask for the '
        'data as CSV, text or a PDF if you need what is in it.'
    )


def _size(n: int) -> str:
    return f'{n} bytes' if n < 1024 else f'{n / 1024:.0f} KB'


def _cell(value) -> str:
    if value is None:
        return ''
    text = str(value).replace('|', '\\|').replace('\n', ' ').strip()
    return text if len(text) <= _CELL else text[:_CELL] + '…'
