"""knowledge_core — the storage-free product-intent KB core (VERTICALS_TO_KNOWLEDGE_PLAN §2.4).

One renderer, two homes. The KB is per-project maintainer-written product intent, and the
SAME block has to reach a prompt from two stacks that share no database:

  services/backend/devtools/knowledge.py — cloud host (Django ORM + Postgres)
  services/orchestrator/knowledge.py     — local/desktop host (SQLite)

§2.4 says "one function, both stacks (parity like `lessons_core.assemble_stats`)". The plan
put the renderer in `devtools/knowledge.py`, but the orchestrator cannot import a Django app
module (the desktop ships `services/orchestrator` + the shared libs and NO backend), so the
pure half lives here exactly once — the identical arrangement `lessons_core` already uses
for the ReasoningBank — and both sides are thin adapters over it. Two adapters computing the
same block two ways is the failure this module exists to make impossible.

Rows cross this boundary as PLAIN DICTS — never Django model instances, never sqlite3.Row.
Nothing here touches storage, clocks, or a framework.

Row dict contract (only the keys a given function reads are required):
  id       : int   (tiebreaker for equal positions; both homes use an int pk)
  text     : str   (one entry = one sentence-ish; TEXT_MAX_CHARS at the boundary)
  status   : str   ('blessed' | 'proposed' | 'retired')
  position : int   (maintainer ordering, ascending)
Extra keys are ignored and preserved, so an adapter may carry its own row object along.

Import contexts (all must keep working — same four as preview_core / lessons_core):
  1. repo dev/tests:  cwd=services/ or PYTHONPATH=services → top-level `knowledge_core`
  2. backend Django:  config/settings.py appends services/ to sys.path when needed
  3. backend Docker:  images build from the REPO ROOT and COPY this dir to /app/knowledge_core
  4. packaged desktop: electron-builder extraResources → Resources/py/knowledge_core
"""

import re

# Caps are CODE-ENFORCED, not prose (council amendment 3 — the anti-vertical-rot clause).
# They live next to the renderer, and both stacks read them from here so neither can drift.
KB_MAX_ENTRIES = 30
KB_MAX_INJECT_CHARS = 4800  # ~1.2k tokens

# v1: a maintainer-created entry is blessed at create. PROPOSED is reserved for the v2
# system-drafting increment; RETIRED is the soft-delete that frees a cap slot.
STATUS_BLESSED = 'blessed'
STATUS_PROPOSED = 'proposed'
STATUS_RETIRED = 'retired'
STATUSES = (STATUS_BLESSED, STATUS_PROPOSED, STATUS_RETIRED)

# CharField(max_length=300) on the cloud model. Named here so the local SQLite adapter
# (which has no column-length enforcement at all) rejects at the same boundary.
TEXT_MAX_CHARS = 300

HEADER = '## Product intent (maintainer-blessed)'

# The 400s. Byte-identical on both stacks — anyone who hits one on the web and then on
# the desktop must not get two different explanations of the same rule. Verbatim from the
# cloud adapter (devtools/api/__init__.py create_knowledge / patch_knowledge), which still spells them
# out inline; these constants are the place they should be read from.
CAP_MESSAGE = (
    f'Knowledge base is full ({KB_MAX_ENTRIES} entries max). Retire an entry before adding another.'
)
CAP_MESSAGE_RESTORE = (
    f'Knowledge base is full ({KB_MAX_ENTRIES} entries max). '
    'Retire an entry before restoring another.'
)
BLANK_TEXT_MESSAGE = 'Entry text is required.'
LONG_TEXT_MESSAGE = f'Entry must be {TEXT_MAX_CHARS} characters or fewer — one intent per entry.'
NOT_FOUND_MESSAGE = 'Knowledge entry not found'

# Truncation is VISIBLE (§2.4): the prompt itself says what was dropped, so an over-budget KB
# is never a silent loss. Verbatim from the plan; the plural stays fixed for byte-parity.
TRUNCATION_MARKER = '[knowledge truncated: {n} entries over budget — trim in the Knowledge tab]'


# One entry is ONE LINE in the prompt: `render_knowledge` writes `'- ' + text`. Anything in
# `text` that reads as block markdown therefore lands *inside* a bullet, and a newline followed
# by `- Bar` FABRICATES a second maintainer-blessed intent nobody wrote. That is the hazard this
# normaliser closes — the formatting is incidental.
#
# Fences are dropped whole (a fence needs its own line; on one line it is noise). One or more
# leading block markers are stripped per line: '- ', '* ', '+ ', '1. ', '1) ', '#'..'######',
# '>'. Inline markdown (**bold**, `code`, [a](b), ~~s~~) is untouched — it survives mid-line
# intact and is the only markdown this surface supports.
_FENCE_RE = re.compile(r'^\s*(?:```|~~~)')
_BLOCK_MARKER_RE = re.compile(r'^(?:[-*+]\s+|\d+[.)]\s+|#{1,6}\s+|>\s*)+')
_WHITESPACE_RE = re.compile(r'\s+')


def normalize_entry_text(text) -> str:
    """Flatten a maintainer-typed entry to the single line it becomes in the prompt.

    Lossy ON PURPOSE, and the loss is the point: indenting continuation lines would keep the
    document shape valid while leaving `- Bar` a nested list item — still a fabricated entry —
    and would spend 2-4 chars a line of a budget that IS the injection budget. The 300-char cap
    already declares an entry to be one thought; preserving paragraph structure inside it
    preserves the wrong mental model.

    Canonical: `budget.ts::normalizeEntryText` mirrors this character-for-character for the
    browser (which normalises at paste/blur so the author SEES the stored string). If the two
    ever disagree, this one is right — same rule as `render_knowledge`.
    """
    raw = (text or '').replace('\r\n', '\n').replace('\r', '\n')
    parts = []
    for line in raw.split('\n'):
        if _FENCE_RE.match(line):
            continue
        line = _BLOCK_MARKER_RE.sub('', line.strip())
        if line.strip():
            parts.append(line)
    return _WHITESPACE_RE.sub(' ', ' '.join(parts)).strip()


def counts_toward_cap(row) -> bool:
    """Retired entries free their slot; everything else occupies one."""
    return (row.get('status') or STATUS_BLESSED) != STATUS_RETIRED


def cap_reached(active_count: int) -> bool:
    """True when a create must be refused with CAP_MESSAGE (400, never a silent drop)."""
    return int(active_count or 0) >= KB_MAX_ENTRIES


def blessed(rows) -> list:
    """Blessed, non-empty entries in their authored order. Injection is blessed-only (D7); the
    ordering tiebreak is the pk, so equal positions are still deterministic."""
    return sorted(
        (
            r
            for r in rows
            if (r.get('status') or STATUS_BLESSED) == STATUS_BLESSED
            and (r.get('text') or '').strip()
        ),
        key=lambda r: (int(r.get('position') or 0), int(r.get('id') or 0)),
    )


def render_knowledge(rows) -> str:
    """The injected block, from any row iterable. Blessed only, position asc:

        ## Product intent (maintainer-blessed)
        - <text>
        - <text>

    Empty KB renders NOTHING — no empty header (§2.4). Over KB_MAX_INJECT_CHARS the block
    truncates at an ENTRY BOUNDARY and appends the visible marker naming how many entries
    were dropped; the marker itself is outside the budget on purpose, because a truncation
    the reader cannot see is the bug this rule exists to prevent.

    Budget accounting: header + '\\n' + each entry line, counted as written. The first entry
    that does not fit ENDS the block — later (smaller) entries are not cherry-picked past it,
    so the rendered prefix is always the author's own top-N."""
    entries = blessed(rows)
    if not entries:
        return ''
    lines = []
    used = len(HEADER)
    dropped = 0
    for row in entries:
        line = '- ' + (row.get('text') or '').strip()
        if dropped or used + 1 + len(line) > KB_MAX_INJECT_CHARS:
            dropped += 1
            continue
        used += 1 + len(line)
        lines.append(line)
    out = '\n'.join([HEADER] + lines)
    if dropped:
        out += '\n' + TRUNCATION_MARKER.format(n=dropped)
    return out


# Per-entry cap on the text copied into a job's injected_context. Entries are ≤300 chars, so
# this truncates nothing today; it bounds the stamped JSON if TEXT_MAX_CHARS ever grows.
INJECTED_TEXT_CAP = 300


def injected_stamp(rows) -> tuple:
    """(block, {'kb_ids': [...], 'kb_texts': [...], 'lesson_ids': []}) — the block to inject
    plus the provenance to stamp on every job of a claim.

    The texts are COPIED, not referenced. Ids alone stop naming anything the moment an entry
    is reworded or deleted, and "which entries did this run see" is a question asked AFTER the
    run, usually because something went wrong — precisely when the KB has since been edited.
    `lesson_ids` starts empty: lessons are recalled after the claim, and only enter the prompt
    when the run's mode is 'on'."""
    ids = injected_ids(rows)
    by_id = {r.get('id'): (r.get('text') or '') for r in rows}
    return render_knowledge(rows), {
        'kb_ids': ids,
        'kb_texts': [by_id.get(i, '')[:INJECTED_TEXT_CAP] for i in ids],
        'lesson_ids': [],
    }


def injected_ids(rows) -> list:
    """The ids render_knowledge actually put in the prompt — what gets stamped as per-run
    visibility (§2.4: record what was INJECTED, never what was available). Derived from the
    same walk as the renderer so the two can never disagree."""
    entries = blessed(rows)
    out = []
    used = len(HEADER)
    for row in entries:
        line = '- ' + (row.get('text') or '').strip()
        if used + 1 + len(line) > KB_MAX_INJECT_CHARS:
            break
        used += 1 + len(line)
        out.append(row.get('id'))
    return out
