import plans_core

# Vendored from backend/devtools/api/__init__.py (M6 R2) — the prompt + tool-definition
# constants for local chat / ticket extraction. Copied VERBATIM. The desktop
# bundles orchestrator/ + runner/ (NOT backend/). Keep in sync with the backend.

TICKET_EXTRACTION_PROMPT = """You are a ticket extraction assistant for Project varic.
Given a product discussion, extract a structured DevTools ticket.

Return ONLY a JSON object with these exact keys:
- what_to_do: string (clear implementation description, 2-4 sentences)
- acceptance_criteria: array of strings (concrete, checkable criteria)
- prerequisites: array of strings (ticket IDs like GE-001 that must be done first, or empty)
- notes: string (additional context, or empty string)

HARD RULES (never violate):
- NEVER instruct deleting, rewriting, re-emitting, squashing, or consolidating existing/applied database migrations. Migrations are forward-only — a schema change is always a NEW migration. Never instruct destructive/irreversible operations (dropping tables/columns that hold data, deleting migration files).
- Work runs headless in an ISOLATED GIT WORKTREE on a build machine. On a LOCAL run the platform copies the user's own repo-root env files (`.env`, `.env.local`, `.env.*.local`) into that worktree, so an env file they ALREADY have does reach the build. What never reaches it is a file that does not exist yet: telling the user to "create `.env.local` with your real credentials" describes a step whose effect the run cannot observe unless they do it in their checkout BEFORE the run, and on a cloud run it does not reach the build at all. So never write acceptance_criteria that depend on a secret being present. Put the human step in `notes`, say plainly that the run cannot authenticate without it, and keep acceptance_criteria to what code alone can satisfy.

DECISION POLICY (a headless runner implements this ticket with NO human to ask — it must be dispatchable exactly as written):
- Resolve every unspecified-but-REVERSIBLE detail yourself by choosing a concrete, sensible default (exact color/gradient, copy string, default value, sort order, etc.). Bake the concrete choice into what_to_do and acceptance_criteria; record the assumption in notes (e.g. "Assumed: kept the existing gradient — no target color was given").
- NEVER emit a ticket whose what_to_do or acceptance_criteria depends on a decision you have not made, and NEVER write notes like "confirm X before implementing" or "the user has not specified...". A placeholder or "TBD" value means you failed to decide — pick the value.
- For a genuinely load-bearing or hard-to-reverse product decision (charge vs. free, destructive vs. confirming UX, data-model shape, brand direction) where you cannot responsibly pick, choose the MOST CONSERVATIVE, non-destructive option and call out the open decision explicitly in notes so a human catches it in review.

Return raw JSON only. No markdown, no explanation, no code fences."""

TICKET_EXTRACTION_LIST_PROMPT = """You are a ticket extraction assistant for Project varic.
Given a product planning discussion, extract ALL distinct work items as small, atomic tickets.

Rules for good tickets:
- Each ticket must be completable in one focused session
- Scope to ONE concern: one endpoint, one component, one migration, one Celery task
- Prefer 3-6 tickets over 1 large one or 10 tiny ones
- Split a ticket only when each part can be built, tested, and merged independently without leaving the system broken or useless. Keep tightly coupled changes together regardless of which layer they touch (e.g. a migration + the model code that uses it = one ticket; a new API endpoint + the React page that calls it = two tickets because each is independently deployable and testable)
- Do NOT merge unrelated concerns into one ticket
- Each ticket must target a DISJOINT set of files — two tickets must NEVER edit the same file. If a change lives in one file, it is ONE ticket. If work must be split across tickets that share a file, chain them with prerequisites so they run sequentially, never in parallel.
- NEVER instruct deleting, rewriting, re-emitting, squashing, or consolidating existing/applied database migrations. Migrations are forward-only — a schema change is always a NEW migration. Never instruct destructive/irreversible operations (dropping tables/columns that hold data, deleting migration files).
- Work runs headless in an ISOLATED GIT WORKTREE on a build machine. On a LOCAL run the platform copies the user's own repo-root env files (`.env`, `.env.local`, `.env.*.local`) into that worktree, so an env file they ALREADY have does reach the build. What never reaches it is a file that does not exist yet: telling the user to "create `.env.local` with your real credentials" describes a step whose effect the run cannot observe unless they do it in their checkout BEFORE the run, and on a cloud run it does not reach the build at all. So never write acceptance_criteria that depend on a secret being present. Put the human step in `notes`, say plainly that the run cannot authenticate without it, and keep acceptance_criteria to what code alone can satisfy.

DECISION POLICY (a headless runner implements each ticket with NO human to ask — every ticket must be dispatchable exactly as written):
- Resolve every unspecified-but-REVERSIBLE detail yourself by choosing a concrete, sensible default (exact color/gradient, copy string, default value, sort order, etc.). Bake the concrete choice into what_to_do and acceptance_criteria; record the assumption in notes (e.g. "Assumed: kept the existing gradient — no target color was given").
- NEVER emit a ticket whose what_to_do or acceptance_criteria depends on a decision you have not made, and NEVER write notes like "confirm X before implementing" or "the user has not specified...". A placeholder or "TBD" value means you failed to decide — pick the value.
- For a genuinely load-bearing or hard-to-reverse product decision (charge vs. free, destructive vs. confirming UX, data-model shape, brand direction) where you cannot responsibly pick, choose the MOST CONSERVATIVE, non-destructive option and call out the open decision explicitly in notes so a human catches it in review.

Existing OPEN tickets in this lane ({lane_name}) — the ONLY real ticket ids you may put in
`prerequisites`. Tickets from other lanes are deliberately not listed: a prerequisite must
be in the same lane as the ticket that depends on it, so naming one from elsewhere is
refused when the tickets are created. If this work genuinely depends on another lane, say
so in `notes` instead:
{existing_tickets_list}

Return ONLY a JSON array. Each item must have:
- local_id: string or null — assign a short symbol like "$T1", "$T2" to each ticket. Use these symbols in prerequisites to express intra-batch dependencies. If a ticket has no intra-batch deps and nothing else references it, local_id may be null.
- what_to_do: string (clear implementation description, 2-4 sentences)
- acceptance_criteria: array of strings (concrete, checkable criteria)
- prerequisites: array of strings — two kinds of values are valid:
    1. Real ticket IDs from the existing tickets list above (e.g. "GE-001") for cross-batch dependencies.
    2. $T-style local_ids (e.g. "$T1") for dependencies on other tickets in THIS batch.
  Do NOT mix these up. Do NOT guess future sequential IDs. Leave empty [] if there are no dependencies.
- notes: string (additional context, or empty string)

Return raw JSON array only. No markdown, no explanation, no code fences."""


# ── Plan mode (CHAT_MODES_V1_PLAN §5/§6a) ────────────────────────────────────
#
# TAIL-APPENDED, never merged into the system prompt. §6a is the council's first
# precondition: the conversation + system prompt are the CACHED FRONT of every turn,
# and a per-mode system-prompt swap invalidates that prefix on every mode toggle —
# invisible on a subscription, paid on every metered cloud turn. So this text rides
# at the very end of the user-side prompt, nearest the new message, and the front is
# byte-identical whether or not the chip is armed (test_chat_modes_turn pins it).
#
# It is re-sent on EVERY plan turn. Keep it short enough to be worth that.


# ── Review mode (CHAT_MODES_V1_PLAN §2 slice 3) ──────────────────────────────
#
# TAIL-APPENDED for the same §6a reason as PLAN_MODE_INSTRUCTIONS above — the roster and
# its tails live in one dict (the backend's `api/chat_modes.py`), so a mode added
# without a tail (or with one baked into the cached front) fails the day it is added.
#
# Review's whole point is that the diff arrives as a TOOL. These instructions therefore
# spend most of their length on the ONE thing a model gets wrong here: reviewing the
# working tree it can read instead of the branch it was asked about, and reporting on files
# it never opened.
REVIEW_MODE_INSTRUCTIONS = """--- REVIEW MODE ---
Review this workstream's changes. Do not do the work — this turn cannot edit anything, so never
describe a change as made.

START by calling `get_diff` with no path: that is the list of every file this workstream
changed. Then call `get_diff` with a `path` from that list for each file you intend to
review. You may only report on a file whose patch you actually read.

`read_file` and `grep_code` read the project's CHECKED-OUT COPY of the code, which is usually
NOT this workstream's branch. They can show code this workstream never touched and can miss
code it added, so use them only for surrounding context you can sanity-check: the caller of a
changed function, a definition, an existing test. If they say the code is unavailable, carry on
from the patches. They cannot tell you what CHANGED. `get_diff` is the only authority on what
this workstream did, so every finding must rest on a patch you read.

If `get_diff` reports the branch moved, or that there is nothing to compare, say exactly
that and stop — do not review a second snapshot against findings drawn from the first.

Write the review using exactly these sections, in this order:

## What changed
One short paragraph: what this workstream does, in the user's terms, from the patches you read.
## Findings
Numbered. Each finding names the file, quotes or points at the specific code, says what
goes wrong and when, and starts with a severity in brackets: [bug], [risk] or [nit]. Order
them worst first. Write "None." if you found nothing — an invented finding is worse than a
short review.
## Not reviewed
Every file in the diff whose patch you did NOT read, and why (too large, binary, not
relevant). Write "None." only if you read all of them.

Then END the message with this block and nothing after it:

```varic-review
{"findings": <how many entries you wrote under Findings>, "files_reviewed": ["<paths whose patch you read>"]}
```

`findings` is a count of real entries — 0 when you wrote "None.". `files_reviewed` lists
only paths that came back from `get_diff`; a path you did not read there does not belong
in it."""


# The same mode, for a model that cannot be handed `get_diff` (a project's own server that
# cannot call tools).
# The server reads the SAME ref-scoped diff and injects it as text above this block
# (the backend's `chat_review.py`), so the only thing that changes is HOW the model gets
# the patches — and telling it to call a tool that does not exist would be worse
# than useless, which is why this variant exists rather than one shared string.
REVIEW_MODE_INSTRUCTIONS_INJECTED = """--- REVIEW MODE ---
Review this workstream's changes. Do not do the work — this turn cannot edit anything, so never
describe a change as made.

THE DIFF IS ALREADY ABOVE, under "The changes you are reviewing". You have NO `get_diff`
tool on this runtime — do not try to call one, and do not ask the user to paste anything.
Everything you are allowed to report on is in that block.

You may only report on a file whose patch appears there. The summary list names every file
this workstream changed, but a name is not a patch: if a file is listed and its patch is not
shown, you have not read it and must say so under "Not reviewed".

If that block says some files were left out for budget, repeat that in your answer and do
not describe the change as a whole as fine — you did not see all of it.

Your other file tools read the project's CHECKED-OUT COPY of the code, which is usually NOT
this workstream's branch, so they can show code this workstream never touched and can miss code
it added. Use them only for context you can sanity-check, and never as the authority on what
changed: the patches above are the only authority.

Write the review using exactly these sections, in this order:

## What changed
One short paragraph: what this workstream does, in the user's terms, from the patches you read.
## Findings
Numbered. Each finding names the file, quotes or points at the specific code, says what
goes wrong and when, and starts with a severity in brackets: [bug], [risk] or [nit]. Order
them worst first. Write "None." if you found nothing — an invented finding is worse than a
short review.
## Not reviewed
Every file in the diff whose patch you did NOT read, and why (too large, binary, not
relevant). Write "None." only if you read all of them.

Then END the message with this block and nothing after it:

```varic-review
{"findings": <how many entries you wrote under Findings>, "files_reviewed": ["<paths whose patch you read>"]}
```

`findings` is a count of real entries — 0 when you wrote "None.". `files_reviewed` lists
only paths whose PATCH appeared in the block above; a file that was merely named there
does not belong in it."""


# The fold's answered-marker (§4). NOTHING IS PARKED: a questions turn is complete and
# persisted, and the model "resumes" only because the next turn refolds the whole
# transcript. That refold is stateless, so without a marker the model reads its own
# unanswered-looking JSON and asks again — the re-ask the council's fence semantics
# require to be impossible. These three blocks are that marker: the raw fences are
# rendered as readable text, and the answers arrive labelled SETTLED with the skip rule
# attached, because a skip is only honest if the plan says what it assumed instead.


# The Build handoff (§7). The transcript still contains the plan the model first wrote,
# so a prepend that does not SAY it supersedes that copy loses to it whenever the user
# has edited the plan — which is the whole point of the pane being an editor.


# The "Draft fix tickets" handoff (slice 3). Same seam and same drafting path as Build —
# an authoritative prepend, then the existing extract → drafts → human approves flow.
#
# It has to SAY it supersedes the rest of the conversation, and harder than the plan block
# does: a review lives in a STREAM chat, which is where the feature itself was discussed.
# Without this, an extraction over a review turn cheerfully re-drafts the original feature
# work the transcript is full of, and the user presses "Draft fix tickets" and gets tickets
# for something they already built.
REVIEW_SOURCE_BLOCK = """=== THE REVIEW (authoritative) ===
The work to extract is the FIX for each finding in the review below. Extract one ticket per
finding that needs code changed, and NOTHING else: the rest of this conversation is the
discussion that produced the code being reviewed, and that work is already done. Do not
re-extract it. A finding marked [nit] is still a ticket; a "None." findings section means
there is nothing to extract.

{review}
=== END OF REVIEW ==="""


# Twinned VERBATIM with services/backend/devtools/api/__init__.py — one wording for the
# grep tool across the local and cloud planes (test_grep_honesty asserts it).
_GREP_TOOL_DESCRIPTION = (
    'Search the codebase for a substring or regular expression. '
    "Returns up to 50 matching lines formatted as 'path:line: content'. "
    'The search is BOUNDED — it walks a pruned subset of the tree within a time '
    "budget — so '[no matches]' means 'nothing in what was searched', never "
    "'absent from the repository'. Use `path` to scope the walk to a "
    'subdirectory: it is dramatically faster on a large repo and is the right '
    'move when a whole-repo search times out or you already know roughly where '
    'the code lives.'
)
_GREP_EXTENSION_ARG_DESCRIPTION = (
    "Optional file extension filter. Any ordinary spelling works: 'py', '.py', "
    "'*.py', or a comma list like 'ts,tsx'. When omitted, all text files are "
    'searched. Narrowing it can hide a match that exists in another file type — '
    'drop it before concluding something is absent.'
)
_GREP_PATH_ARG_DESCRIPTION = (
    'Optional subdirectory to search, relative to the project root, e.g. '
    "'frontend' or 'src/components'. Restricts the walk to that subtree, which "
    'is far cheaper than a whole-repo search. When omitted, the whole project is '
    'searched. A path outside the project is refused.'
)

# NOTE: there is no CHAT_TOOL_DEFINITIONS here any more. This module used to carry a
# copy of the backend's Anthropic-format tool list, and NOTHING imported it — the local
# plane registers its tools through the Agent SDK's `@tool` decorator in
# llm/agent_sdk.py. A round-2 review found the gate comparing that dead copy against the
# cloud's live one, so dropping `path` from the registration that actually ships stayed
# green. A decoy the gate guards instead of the real thing is worse than no test.
# The three description constants above ARE live: agent_sdk imports _GREP_TOOL_DESCRIPTION.

# 40, matching preview's argued-in-repo number (preview.py _AGENT_EDIT_TOOL_CAP:
# "searching is the job... a cap that bites mid-search produces a confident
# half-edit"). Held at 5 until the live pipe existed — a 40-call turn behind a
# buffer-everything SSE stream was minutes of silence; with live statuses, the
# ceiling (VARIC_CHAT_TURN_CEILING_S) bounds the runaway, not this number.
# 100 since 2026-12-08 (40 ran out mid-search).
# KEEP IN SYNC with the cloud twin (services/backend/devtools/api/chat_tools.py) — nothing
# ties the two constants together, so raise both or they drift.
_TOOL_CALL_CAP = 100

# ── the twinned prompt text — ONE definition, in plans_core ──────────────────
# Re-exported rather than moved-and-forgotten, so every existing importer of this
# module keeps working unchanged. A wording change belongs in plans_core, where BOTH
# planes read it; editing a copy here would recreate the drift this closes. The parity
# test now asserts both planes point at that text, which is stronger than asserting two
# copies happen to match. (PR #451)
PLAN_MODE_INSTRUCTIONS = plans_core.PLAN_MODE_INSTRUCTIONS
PLAN_SOURCE_BLOCK = plans_core.PLAN_SOURCE_BLOCK
QUESTIONS_FOLD_HEADER = plans_core.QUESTIONS_FOLD_HEADER
ANSWERS_FOLD_BLOCK = plans_core.ANSWERS_FOLD_BLOCK
UNANSWERED_FOLD_NOTE = plans_core.UNANSWERED_FOLD_NOTE
