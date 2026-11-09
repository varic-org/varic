"""The extraction prompts and their prereq/plan context blocks.

Lifted verbatim out of `api.py`, which re-exports everything defined here. Shared
names are read as `api.<name>` - one address per helper, and never a by-value
import, so a test that patches it on `devtools.api` reaches the real call site.
"""

import uuid

# The shared, storage-free plan layer (fences + the runner handoff block). Imported under an
# underscore alias at module scope because the module-level constants below are built from
# it; the function-local `import plans_core` calls further down predate this and still read
# fine as local imports.
import plans_core as _plans_core
from llm_core.prompts.chat import REVIEW_SOURCE_BLOCK
from plans_core.review import REVIEW_TAG, parse_review_fence

from .. import api
from ..models import DevToolsMessage, DevToolsTicket
from .knowledge import project_knowledge_block


def _notes_with_spec_warnings(notes: str, what_to_do: str, acceptance_criteria: list) -> str:
    """Non-fatal: surface destructive-spec lint hits inline on the extracted ticket
    so the user/implementer sees the corrective guidance pre-creation. Migration
    hits become the forward-only safety constraint; other hits become spec warnings.
    Creation is non-blocking everywhere."""
    return api._notes_with_guardrail(notes, what_to_do, acceptance_criteria)


EXTRACT_SINGLE_TICKET_PROMPT = """You are a ticket extraction assistant for Project varic.
Given a fragment of a product discussion, determine whether it describes a NEW work item
or duplicates a ticket that has already been extracted from this same conversation.

Already-converted tickets from this conversation (DO NOT re-extract these):
{already_converted}

Return ONLY a JSON object. Two possible shapes:

Shape A — duplicate detected:
{{
  "is_duplicate": true,
  "related_to": "<title of the existing ticket this duplicates>",
  "suggestion": "<brief explanation why it is a duplicate>"
}}

Shape B — new ticket:
{{
  "is_duplicate": false,
  "title": "<short, imperative title, max 80 chars>",
  "what_to_do": "<clear implementation description, 2-4 sentences>",
  "acceptance_criteria": ["<concrete, checkable criterion>", ...],
  "prerequisites": [],
  "notes": "<additional context, or empty string>"
}}

DECISION POLICY (a headless runner implements this ticket with NO human to ask — it must be dispatchable exactly as written):
- Resolve every unspecified-but-REVERSIBLE detail yourself by choosing a concrete, sensible default (exact color/gradient, copy string, default value, sort order, etc.). Bake the concrete choice into what_to_do and acceptance_criteria; record the assumption in notes (e.g. "Assumed: kept the existing gradient — no target color was given").
- NEVER emit a ticket whose what_to_do or acceptance_criteria depends on a decision you have not made, and NEVER write notes like "confirm X before implementing" or "the user has not specified...". A placeholder or "TBD" value means you failed to decide — pick the value.
- For a genuinely load-bearing or hard-to-reverse product decision (charge vs. free, destructive vs. confirming UX, data-model shape, brand direction) where you cannot responsibly pick, choose the MOST CONSERVATIVE, non-destructive option and call out the open decision explicitly in notes so a human catches it in review.

Return raw JSON only. No markdown, no explanation, no code fences."""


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


PLAN_SOURCE_BLOCK = _plans_core.PLAN_SOURCE_BLOCK


def _knowledge_prompt_suffix(project) -> str:
    """The blessed knowledge block as a system-prompt suffix ('' when the KB is empty).
    Always-inject (D7) — there is no retrieval layer in v1, the caps are the safety."""
    block, _ids = project_knowledge_block(project)
    return f'\n\n{block}' if block else ''


def _plan_source_block(project, plan_id: str) -> str:
    """The Build handoff's authoritative block (§7), or '' when there is no plan.

    Reads the plan's CURRENT bytes, so the user's edits in the pane win over the draft the
    model first wrote — which is still sitting in the transcript this same prompt carries.
    That is why the block SAYS it supersedes: a prepend that did not would lose to the
    stale copy exactly when the pane had been used for its purpose."""
    from .. import plans as plans_mod

    plan_id = (plan_id or '').strip()
    if not plan_id:
        return ''
    plan = plans_mod.read_plan(project, plan_id)
    if plan is None or not (plan.content or '').strip():
        return ''
    return api.PLAN_SOURCE_BLOCK.format(plan=plan.content.strip())


def _review_source_block(conversation, review_id: str) -> str:
    """The "Draft fix tickets" handoff block, or '' when there is no review.

    A review has no document: its source is the review MESSAGE, read back from the
    transcript. `review_id` arrives from the client, so it is honoured only for a reply in
    THIS conversation; anything else seeds nothing rather than failing the draft, the
    same rule an unknown plan gets. The metadata block is plumbing for the card and has no
    business in the prompt that drafts the tickets."""
    review_id = (review_id or '').strip()
    try:
        uuid.UUID(review_id)
    except ValueError:
        return ''
    message = (
        DevToolsMessage.objects.filter(pk=review_id, conversation=conversation)
        .exclude(role=DevToolsMessage.Role.USER)
        .first()
    )
    # Only a message that IS a review: one usable `varic-review` block. An ordinary answer,
    # or one with two blocks, seeds nothing. This cannot prove the review's card was ever
    # shown (the exit gate's verdict is not stored), only that the message has its shape.
    if message is None or parse_review_fence(message.content)[0] is None:
        return ''
    body = _plans_core.substitute_fence(message.content, REVIEW_TAG, '').strip()
    return REVIEW_SOURCE_BLOCK.format(review=body) if body else ''


def _prereq_candidates(project, conversation) -> str:
    """The prerequisite menu handed to the extraction model — exactly the set creation will
    accept, nothing wider. Two filters, each from a real failure:

      · OPEN only. A freshly extracted ticket must never depend on an already-closed ticket;
        the model was being shown `done` tickets and wiring prereqs to them (dogfood F20).
      · SAME LANE only. _assert_prereqs_same_lane refuses a prereq outside the new ticket's
        lane, but the menu was the whole project — so the model was invited to pick exactly
        what creation would then refuse. Found on the first real Build of an extracted
        plan: "S14-001 is in stream 14; ticket lane is stream 19".

    The lane is the CONVERSATION's stream (NULL = General), which is what create_tickets_batch
    stamps on the tickets it creates, so the menu and the rule cannot disagree.

    Twin of orchestrator/chat.py:_extract_prep."""
    rows = (
        DevToolsTicket.objects.filter(project=project, stream_id=conversation.stream_id)
        .exclude(status='done')
        .order_by('id')
        .values_list('id', 'what_to_do')
    )
    return '\n'.join(f'- {tid}: {desc[:80]}' for tid, desc in rows) or '(none yet)'


def _extraction_system_prompt(project, conversation, plan_id: str, review_id: str = '') -> str:
    """The list-extraction system prompt, with both injected blocks in reading order.

    PREPENDED, both of them, for the same reason: the "return raw JSON array only"
    instruction has to stay the last thing the model reads. The plan sits between the
    product intent and the extraction rules, so the order is
    product intent -> the approved plan -> how to shape tickets.

    It builds the candidate menu itself rather than taking it as an argument: the two
    extraction routes had eight identical lines each, which is how one of them would have
    kept the whole-project menu after the other was fixed."""
    prompt = api.TICKET_EXTRACTION_LIST_PROMPT.format(
        existing_tickets_list=api._prereq_candidates(project, conversation),
        lane_name=api._lane_label(conversation.stream_id),
    ) + _knowledge_prompt_suffix(project)
    # The plan wins when both are sent: one authoritative source, never two.
    block = _plan_source_block(project, plan_id) or _review_source_block(conversation, review_id)
    return f'{block}\n\n{prompt}' if block else prompt
