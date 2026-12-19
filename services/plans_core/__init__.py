"""plans_core — the storage-free plan/questions FENCE layer (CHAT_MODES_V1_PLAN §4–§5).

One parser, two homes. A plan turn's output is text, and the SAME text has to be understood
by two stacks that share no database:

  services/backend/devtools/plans.py  — cloud host (Django ORM + Postgres, ROW-canonical)
  services/orchestrator/plans/__init__.py      — local/desktop host (SQLite, FILE-canonical)

This is the arrangement `knowledge_core` and `lessons_core` already use, and for the same
reason: the orchestrator cannot import a Django app module (the desktop ships
`services/orchestrator` + the shared libs and NO backend), so the pure half lives here
exactly once and both sides are thin storage adapters over it. Two parsers reading one
protocol two ways is precisely the drift a plane-crossing artifact cannot afford — a plan
that parses on the desktop and renders as prose on the web is the same product bug either
way round.

NOTHING HERE TOUCHES STORAGE, CLOCKS, PATHS OR A FRAMEWORK. Text in, plain dicts out.

MIGRATION DONE (2026-08-16). `services/orchestrator/plans/__init__.py` carried a private copy of
every function below while slice 2 was in flight; it now RE-EXPORTS them from here, so
there is one implementation and no second signature to drift.
`devtools.tests.test_chat_modes_twin.PlansCoreTwinTest` — which executed both copies over a shared
corpus and is what made the deletion provably a no-op — is kept, now pinning the local
plane's aliases to this module. Its cost is two subtests; its value is that any future
"just a small local tweak" to a fence rule fails loudly instead of splitting the protocol
in half again.
"""

import json
import re

# ── the metadata fence (§5) ──────────────────────────────────────────────────

PLAN_TAG = 'varic-plan'
QUESTIONS_TAG = 'varic-questions'
ANSWERS_TAG = 'varic-answers'

MAX_QUESTIONS = 2  # §4: max 2 per block, one block per turn, answered in ONE send
MIN_OPTIONS = 2
MAX_OPTIONS = 5
_OPTION_IDS = 'abcde'  # positional ids when the model omits them (len == MAX_OPTIONS)

_FENCE_OPEN = re.compile(r'^ {0,3}(`{3,})[ \t]*([^`]*)$')
_FENCE_CLOSE = re.compile(r'^ {0,3}(`{3,})[ \t]*$')


def scan_fences(lines: list[str]) -> list[dict]:
    """Every fenced block in order, closed or not. Walking the blocks (rather than regexing
    for the tag) is what stops a ```python block earlier in the message from swallowing the
    plan fence — or a stray ``` inside prose from inventing one."""
    out: list[dict] = []
    i, n = 0, len(lines)
    while i < n:
        m = _FENCE_OPEN.match(lines[i])
        if not m:
            i += 1
            continue
        ticks, info = len(m.group(1)), m.group(2).strip()
        j, close = i + 1, None
        while j < n:
            c = _FENCE_CLOSE.match(lines[j])
            if c and len(c.group(1)) >= ticks:
                close = j
                break
            j += 1
        out.append(
            {
                'info': info,
                'body': lines[i + 1 : close if close is not None else n],
                'start': i,
                'end': close,
            }
        )
        i = (close + 1) if close is not None else n
    return out


def names_tag(info: str, tag: str) -> bool:
    """The info string must NAME the tag. `varic-plan`, `json varic-plan` and `varic-plan json`
    all count; a bare ```json fence does NOT — treating any JSON block as plan metadata is how
    a code example in the answer becomes the plan's title."""
    return tag in info.replace(',', ' ').split()


def parse_plan_fence(text: str) -> tuple[dict | None, str]:
    """Extract the ```varic-plan metadata block from an assistant message.

    Returns `(meta, '')` on success — meta being `{'title': str, 'cited_files': [str]}` — or
    `(None, reason)` otherwise, where reason is one of: absent, multiple_fences,
    unclosed_fence, empty_fence, bad_json, not_an_object, missing_title, bad_cited_files.

    NEVER raises and NEVER half-parses: this runs on model output on every plan turn, and a
    partially-trusted title is worse than no plan card. Tolerates leading/trailing prose, extra
    info-string tokens, CRLF, and whitespace/newlines inside the fence."""
    fences = [f for f in scan_fences((text or '').splitlines()) if names_tag(f['info'], PLAN_TAG)]
    if not fences:
        return None, 'absent'
    if len(fences) > 1:
        return None, 'multiple_fences'
    fence = fences[0]
    if fence['end'] is None:
        return None, 'unclosed_fence'
    raw = '\n'.join(fence['body']).strip()
    if not raw:
        return None, 'empty_fence'
    try:
        data = json.loads(raw)
    except ValueError:
        return None, 'bad_json'
    if not isinstance(data, dict):
        return None, 'not_an_object'
    # STRING ONLY, and str() is not a parser. `str(x or '')` accepted every truthy
    # non-string JSON can carry and coerced it into a title: 5 became '5', True became
    # 'True', ['a'] became "['a']". The client refuses all of them (typeof !== 'string'),
    # so the server minted a plan ROW the client would never draw a card for — the ghost
    # card inverted into a ghost row, which is the same divergence the corpus was built to
    # end, surviving on the types the corpus did not enumerate. Only `{"title": 0}` was
    # pinned, and 0 agreed by luck: it is falsy in Python and non-string in JS.
    # Now both ends answer 'a title is a string'. (PR #451 review 5)
    raw_title = data.get('title')
    title = raw_title.strip() if isinstance(raw_title, str) else ''
    if not title:
        return None, 'missing_title'
    cited = data.get('cited_files') or []
    if not isinstance(cited, list):
        return None, 'bad_cited_files'
    # Same rule for the elements, for the same reason: `str(p)` rendered None as 'None'
    # where JS renders 'null', {} as '{}' where JS renders '[object Object]', and [] as
    # '[]' where JS drops it. A non-string in a FILE LIST is not a path under either
    # spelling — both ends now drop it rather than inventing a filename.
    return {
        'title': title,
        'cited_files': [p.strip() for p in cited if isinstance(p, str) and p.strip()],
    }, ''


def plan_body(text: str) -> str:
    """The plan's markdown — the message with the metadata fence removed. This is what the
    plan row stores: the fence is plumbing for the card, the Build handoff and the gate, and
    it has no business in a document the user reads and edits."""
    lines = (text or '').splitlines()
    drop: set[int] = set()
    for fence in scan_fences(lines):
        if not names_tag(fence['info'], PLAN_TAG):
            continue
        end = fence['end'] if fence['end'] is not None else len(lines) - 1
        drop.update(range(fence['start'], end + 1))
    # Close the GAP the fence left — and only that gap. This used to be a global
    # `re.sub(r'\n{3,}', '\n\n', kept)`, which rewrote blank-line runs ANYWHERE in the
    # document, including inside the plan's own fenced code blocks: a user's snippet with
    # three blank lines came back with two, silently, before they ever saw the plan. This
    # module removes a metadata fence; it does not get to reformat the prose around it.
    # (Found by the review-sweep over PR #451.)
    #
    # Removing a fence can leave the blank line above it AND the blank line below it
    # adjacent, so one of the pair goes with the fence. Trailing is preferred, because
    # the blank ABOVE belongs to whatever preceded the fence.
    seams = []
    for i in sorted(drop):
        if (i - 1) not in drop:
            seams.append(i)
    for start in seams:
        end = start
        while end in drop:
            end += 1
        before_blank = start > 0 and not lines[start - 1].strip()
        after_blank = end < len(lines) and not lines[end].strip()
        if before_blank and after_blank:
            drop.add(end)  # the fence's own trailing blank
    kept = '\n'.join(line for i, line in enumerate(lines) if i not in drop)
    return kept.strip()


# ── the questions/answers fences (§4) ────────────────────────────────────────
#
# THE PROTOCOL IS TEXT, AND THE TRANSCRIPT IS THE STATE. A plan turn that cannot settle
# something ENDS with one ```varic-questions block instead of a plan; the answer is the next
# ordinary send, carrying the mirror ```varic-answers block the client composes. Nothing is
# parked, nothing is resumed, no endpoint exists — which is why the only thing that can go
# wrong here is a fence, and why the failure semantics below are binding rather than
# defensive: a half-parsed ask renders as dead UI, and R6 forbids exactly that.
#
#   * ONE block per turn. Two blocks means the model asked twice in a message the client can
#     only answer once — `multiple_fences`, and the turn renders as ordinary prose.
#   * TERMINAL. §4 says the asking turn ENDS with the block. Trailing PROSE is ordinary turn
#     content and still renders — but another FENCE after it means the block was an
#     illustration mid-message, so it is refused as `not_terminal`. Answers carry NO
#     terminality rule: the user composes that block and may type anything around it.
#   * NEVER half-parse. Malformed/partial/unclosed/oversized ⇒ (None, reason).
#   * HONESTY OVER STRICTNESS on the badge, and only on the badge: a `recommended` option
#     with no `evidence` loses the FLAG, never the block (§4: no citation, no badge). Two
#     evidenced recommendations mean the model contradicted itself — both flags drop, and the
#     question stays pressable.


def _fence_json(
    text: str, tag: str, *, terminal: bool = False, lines: list[str] | None = None
) -> tuple[dict | None, str]:
    """The single `tag` fence's JSON object, or (None, reason). Shared shape for both
    parsers: absent, multiple_fences, unclosed_fence, not_terminal, empty_fence, bad_json,
    not_an_object. `lines` is `text` already split, for a caller with its own line rule."""
    fences = scan_fences((text or '').splitlines() if lines is None else lines)
    mine = [f for f in fences if names_tag(f['info'], tag)]
    if not mine:
        return None, 'absent'
    if len(mine) > 1:
        return None, 'multiple_fences'
    fence = mine[0]
    if fence['end'] is None:
        return None, 'unclosed_fence'
    if terminal and fences[-1] is not fence:
        return None, 'not_terminal'
    raw = '\n'.join(fence['body']).strip()
    if not raw:
        return None, 'empty_fence'
    try:
        data = json.loads(raw)
    except ValueError:
        return None, 'bad_json'
    if not isinstance(data, dict):
        return None, 'not_an_object'
    return data, ''


def parse_questions_fence(text: str) -> tuple[dict | None, str]:
    """Extract the ```varic-questions block from an assistant message.

    Returns `({'questions': [...]}, '')` or `(None, reason)`. Every question comes back
    NORMALIZED — `{'id', 'text', 'multi', 'options': [{'id', 'label', 'recommended',
    'evidence'}]}`, `multi` true when several options may be chosen together,
    with ids filled in positionally when the model omitted them — so the client and the fold
    read one shape and never a half-populated one.

    NEVER raises. Duplicate ids are refused rather than deduplicated: the answers block maps
    BY id, so two questions called q1 would silently answer the wrong one."""
    data, reason = _fence_json(text, QUESTIONS_TAG, terminal=True)
    if data is None:
        return None, reason
    raw_questions = data.get('questions')
    if not isinstance(raw_questions, list):
        return None, 'bad_questions'
    if not raw_questions:
        return None, 'no_questions'
    if len(raw_questions) > MAX_QUESTIONS:
        return None, 'too_many_questions'

    questions, seen = [], set()
    for i, raw_q in enumerate(raw_questions):
        if not isinstance(raw_q, dict):
            return None, 'bad_question'
        q_text = str(raw_q.get('text') or '').strip()
        if not q_text:
            return None, 'bad_question'
        q_id = str(raw_q.get('id') or '').strip() or f'q{i + 1}'
        if q_id in seen:
            return None, 'duplicate_question_id'
        seen.add(q_id)

        raw_options = raw_q.get('options')
        if not isinstance(raw_options, list):
            return None, 'bad_options'
        if not MIN_OPTIONS <= len(raw_options) <= MAX_OPTIONS:
            return None, 'bad_options'
        options, option_ids = [], set()
        for j, raw_o in enumerate(raw_options):
            if not isinstance(raw_o, dict):
                return None, 'bad_option'
            label = str(raw_o.get('label') or '').strip()
            if not label:
                return None, 'bad_option'
            o_id = str(raw_o.get('id') or '').strip() or _OPTION_IDS[j]
            if o_id in option_ids:
                return None, 'duplicate_option_id'
            option_ids.add(o_id)
            evidence = str(raw_o.get('evidence') or '').strip()
            options.append(
                {
                    'id': o_id,
                    'label': label,
                    # No citation, no badge (§4) — the flag drops, the option stays.
                    'recommended': bool(raw_o.get('recommended')) and bool(evidence),
                    'evidence': evidence,
                }
            )
        if sum(1 for o in options if o['recommended']) > 1:
            for o in options:
                o['recommended'] = False
        questions.append({'id': q_id, 'text': q_text, 'multi': raw_q.get('multi') is True,
                          'options': options})  # fmt: skip
    return {'questions': questions}, ''


def parse_answers_fence(text: str) -> tuple[dict | None, str]:
    """Extract the ```varic-answers block the client composed onto an ordinary send.

    Returns `({'answers': [...]}, '')` or `(None, reason)`. Every answer comes back as
    `{'id', 'option', 'options', 'other', 'skip'}` with exactly one of option/other/skip
    meaning something. `option` may be a list (a multi question's choices): `options` holds
    every chosen id, `option` the first.

    SKIP IS DERIVED, never trusted: an answer with neither a chosen option nor free text IS a
    skip, and an explicit `"skip": true` alongside a real choice does not un-choose it.

    `other` beats `option` when a client sends both — the user's own words carry information
    the option id cannot reconstruct."""
    data, reason = _fence_json(text, ANSWERS_TAG)
    if data is None:
        return None, reason
    raw_answers = data.get('answers')
    if not isinstance(raw_answers, list):
        return None, 'bad_answers'
    if not raw_answers:
        return None, 'no_answers'
    if len(raw_answers) > MAX_QUESTIONS:
        # A block asks at most MAX_QUESTIONS, so a longer mirror is not a mirror of
        # anything that was asked.
        return None, 'too_many_answers'

    answers, seen = [], set()
    for raw_a in raw_answers:
        if not isinstance(raw_a, dict):
            return None, 'bad_answer'
        a_id = str(raw_a.get('id') or '').strip()
        if not a_id:
            return None, 'bad_answer'
        if a_id in seen:
            return None, 'duplicate_answer_id'
        seen.add(a_id)
        other = str(raw_a.get('other') or '').strip()
        option = raw_a.get('option')
        chosen = option if isinstance(option, list) else [option]
        if len(chosen) > MAX_OPTIONS:
            return None, 'bad_answer'
        picked = (str(o or '').strip() for o in chosen)
        options = [] if other else list(dict.fromkeys(o for o in picked if o))
        answers.append({'id': a_id, 'option': options[0] if options else '', 'options': options,
                        'other': other, 'skip': not options and not other})  # fmt: skip
    return {'answers': answers}, ''


def substitute_fence(text: str, tag: str, replacement: str) -> str:
    """Swap the single `tag` fenced block for `replacement` — how the fold shows the model a
    settled question instead of the raw JSON it emitted (§4's answered-marker).

    Returns the text UNCHANGED when there is not exactly one closed block of that tag: this
    is a rendering nicety, and a fold that mangled a turn to prettify it would be a worse bug
    than the JSON it was hiding."""
    lines = (text or '').splitlines()
    mine = [f for f in scan_fences(lines) if names_tag(f['info'], tag)]
    if len(mine) != 1 or mine[0]['end'] is None:
        return text or ''
    fence = mine[0]
    kept = (
        lines[: fence['start']] + ([replacement] if replacement else []) + lines[fence['end'] + 1 :]
    )
    return '\n'.join(kept)


# ── the RUNNER handoff block (§7) — one wording, both planes ────────────────
#
# Rendered server-side AT CLAIM and shipped in the claim payload beside `knowledge_block`,
# which the runner injects verbatim. Self-headed for the same reason the knowledge block is:
# the runner must stay dumb, and a block that carries its own frame cannot be double-headed
# by whatever slot it lands in.
#
# Deliberately NOT the extraction wording. The extractor is being told "turn this into
# tickets"; the worker is being told "here is why your ticket exists" — and the worker has
# ONE scoped, human-approved ticket. A block that read as an instruction would invite it to
# implement the whole plan, which is the opposite of the approval gate.
#
# The bytes are always the SNAPSHOT taken at Build (`built_content`), never the plan's
# current content — see each plane's `approved_bytes`.
#
# It lives HERE rather than in either host because both planes render it: the cloud claim
# (devtools/api/__init__.py) and the local claim (orchestrator/app.py) hand the SAME runner the same
# payload, and a wording that drifted between them would be a different prompt depending on
# which control plane a box happened to claim from.
RUNNER_PLAN_BLOCK = """## The approved plan (background for this ticket)
This ticket was created from the plan below, which a human reviewed and approved at
revision {revision}. It is CONTEXT, not your assignment: implement the ticket you were
given, not the whole plan. Where the ticket and the plan disagree, the TICKET wins — it is
the scoped unit of work a human actually approved.

{plan}
## End of the approved plan"""


# ── the twinned PROMPT text (§4/§5) ──────────────────────────────────────────
#
# These five constants are read by BOTH planes and were, until 2026-08-17, pasted verbatim
# into each — policed only by a byte-equality test. That test is a good tripwire and a poor
# mechanism: it only functions where cross-import is possible, and a wording edit on one side
# means plan mode issues literally different instructions depending on where the user runs.
# The fence parser in this module was already shared for exactly that reason; so is the
# runner's plan block (`RUNNER_PLAN_BLOCK`). The prompts had simply not followed yet.
#
# THEY LIVE HERE, in the package both planes already import, and each plane re-exports them so
# every existing importer keeps working. The parity test stays — it now asserts both planes
# point at THIS text, which is a stronger claim than "the two copies happen to match".
# (Reported on PR #451.)

PLAN_MODE_INSTRUCTIONS = """--- PLAN MODE ---
Answer the message above with a PLAN. Do not do the work.

Explore the repository FIRST with your read-only tools, then write the plan from what
you actually read. This turn cannot edit anything, so never describe a change as made.

ASKING INSTEAD (optional, at most once): if the repository genuinely cannot settle
something that would change the plan, ask the user rather than guessing. Then this turn
is ONLY the question — END the message with one block of this exact shape and write no
plan and no second block:

```varic-questions
{"questions": [{"id": "q1", "text": "<the question>", "options": [
  {"id": "a", "label": "<option>", "recommended": true, "evidence": "<a repo path or finding you actually read>"},
  {"id": "b", "label": "<option>"}]}]}
```

Rules for asking: at most 2 questions, 2-5 options each, at most ONE option marked
`recommended` and only with `evidence` naming something you actually read — an
unevidenced recommendation is dropped. Ask only what changes the plan; never ask what
the repository already answers, and never ask more than one such turn in a row.
If the conversation ALREADY contains the user's answers (or says they skipped), do NOT
ask again — write the plan now.

Otherwise write the plan, using exactly these sections, in this order:

## Current state
How it works today, citing the real file paths you opened.
## Goal
What is true once this is done, in the user's terms.
## Approach
The ordered steps, each naming the files it touches.
## Out of scope
What this deliberately does not do, naming anything the user's answers ruled out.
## Assumptions (unconfirmed)
ONLY when a question of yours went unanswered or skipped: one line per assumption you
had to make instead, naming the choice you took. Omit this section entirely otherwise.
## Open questions
Anything the repo could not settle. Write "None." if there are none.

Then END the message with this block and nothing after it:

```varic-plan
{"title": "<short title, max 8 words>", "cited_files": ["<paths you read>"]}
```

Every path in `cited_files` is CHECKED against the repository. List only real,
repo-relative paths of files you actually opened — never an invented or guessed one."""

PLAN_SOURCE_BLOCK = """=== THE PLAN (authoritative) ===
The work to extract is the plan below. These are the user's CURRENT bytes, and they
SUPERSEDE any earlier version of this plan in the conversation — where the two differ
the text below wins and the transcript copy is stale. Extract tickets for THIS plan.

{plan}
=== END OF PLAN ==="""

QUESTIONS_FOLD_HEADER = 'You asked the user these questions:'

ANSWERS_FOLD_BLOCK = """=== THE USER'S ANSWERS (settled) ===
{answers}

These questions are ANSWERED — do NOT ask them again. Write the plan now. For anything
skipped or unanswered above, take the most conservative option and name what you assumed
under "## Assumptions (unconfirmed)".
=== END OF ANSWERS ==="""

UNANSWERED_FOLD_NOTE = """[The user did not answer the questions above — treat them as SKIPPED. Do NOT ask them
again: write the plan, and name what you assumed under "## Assumptions (unconfirmed)".]"""

_ASK_START = 'ASKING INSTEAD (optional, at most once)'
_ASK_END = 'write the plan now.\n\n'


def plan_instructions(settled: bool = False) -> str:
    """PLAN_MODE_INSTRUCTIONS; once the user answered (or walked past) an ask, without the
    option to ask. "Never ask twice in a row" was only a sentence a model could ignore; a turn
    that is not offered the ask cannot re-ask, whichever model answers it."""
    if not settled:
        return PLAN_MODE_INSTRUCTIONS
    a = PLAN_MODE_INSTRUCTIONS.index(_ASK_START)
    b = PLAN_MODE_INSTRUCTIONS.index(_ASK_END, a) + len(_ASK_END)
    return (
        PLAN_MODE_INSTRUCTIONS[:a]
        + "The user's questions are settled: ask nothing this turn, write the plan now.\n\n"
        + PLAN_MODE_INSTRUCTIONS[b:]
    )


def is_settled(content) -> bool:
    """Whether a folded user message carries the fold of an answered or skipped ask."""
    text = (
        content
        if isinstance(content, str)
        else ' '.join(b.get('text', '') for b in content if isinstance(b, dict))
    )
    return ANSWERS_FOLD_BLOCK.split('\n', 1)[0] in text or UNANSWERED_FOLD_NOTE in text
