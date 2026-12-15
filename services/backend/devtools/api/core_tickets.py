"""Ticket rendering, id allocation and the migration-safety spec lint.

Lifted verbatim out of `api.py`, which re-exports everything defined here. Shared
names are read as `api.<name>` - one address per helper, and never a by-value
import, so a test that patches it on `devtools.api` reaches the real call site.
"""

import re

from django.db import IntegrityError, transaction
from django.db.models import OuterRef, Subquery

from .. import api, ticket_stop
from ..models import DevToolsTicket, Project, RunJob, RunSession
from ..schemas import TicketRow

# ---------------------------------------------------------------------------
# Quality guardrails (postmortem prevention)
#   #1 ticket-spec safety lint — block destructive migration directives
#   #2 same-file parallel guard — never run two same-file tickets in parallel
# ---------------------------------------------------------------------------

# History-mutating verbs: only make sense against EXISTING migration history, so a
# bare "migration" co-location is enough to BLOCK (re-emit/squash/consolidate of
# prior work mutates applied history; re-generate likewise).
_HISTORY_VERB = r'(?:re-?emit\w*|re-?generat\w*|squash\w*|consolidat\w*)'


# Generic destructive verbs. On their own next to a bare "migration" these are
# ambiguous (e.g. "remove the migration banner") → WARN, not BLOCK. They only
# BLOCK when paired with a migration FILE or an artifact qualifier.
_GENERIC_VERB = (
    r'(?:delet\w*|remov\w*|rewrit\w*|wipe\w*|purg\w*|reset\w*|nuk\w*|blow\s+away|get\s+rid\s+of)'
)


# Any destructive verb (generic + history).
_DESTRUCTIVE_VERB = rf'(?:{_GENERIC_VERB}|{_HISTORY_VERB})'


# Window of non-anchor chars allowed between a verb and the migration noun.
_GAP = r'[\w\s,./"\'-]{0,60}?'


# Artifact qualifier marking "migration(s)" as REAL existing history — when present
# next to a destructive verb, BLOCK. Numeric ids (0041) and clean/initial/tangled
# count: "re-emit a clean initial migration", "rewrite the existing 0041 migration".
_ARTIFACT_QUAL = r'(?:existing|prior|applied|already-?applied|old|previous|past|tangled|clean|initial|the\s+\d{3,4}|\d{3,4})'


# BLOCK rule 1: history-mutating verb co-located with a bare migration (either order).
_BLOCK_HISTORY = [
    re.compile(rf'\b{_HISTORY_VERB}\b{_GAP}\bmigrations?\b', re.IGNORECASE),
    re.compile(rf'\bmigrations?\b{_GAP}\b{_HISTORY_VERB}\b', re.IGNORECASE),
]


# BLOCK rule 2: any destructive verb near a migration FILE(s).
_BLOCK_FILE = [
    re.compile(rf'\b{_DESTRUCTIVE_VERB}\b{_GAP}\bmigrations?\s+files?\b', re.IGNORECASE),
    re.compile(rf'\bmigrations?\s+files?\b{_GAP}\b{_DESTRUCTIVE_VERB}\b', re.IGNORECASE),
]


# BLOCK rule 3: any destructive verb + migration qualified as a real artifact. The
# qualifier may sit between the verb and the noun ("rewrite the existing 0041
# migration") or be carried by the noun itself.
_BLOCK_ARTIFACT = [
    re.compile(
        rf'\b{_DESTRUCTIVE_VERB}\b[\w\s,./"\'-]{{0,40}}?\b{_ARTIFACT_QUAL}\b[\w\s,./"\'-]{{0,20}}?\bmigrations?\b',
        re.IGNORECASE,
    ),
    re.compile(
        rf'\b{_ARTIFACT_QUAL}\b[\w\s,./"\'-]{{0,20}}?\bmigrations?\b{_GAP}\b{_DESTRUCTIVE_VERB}\b',
        re.IGNORECASE,
    ),
]


# WARN: a generic destructive verb near a BARE migration(s) with no file/artifact
# qualifier (the ambiguous middle — surfaced, never a 400).
_WARN_BARE = [
    re.compile(rf'\b{_GENERIC_VERB}\b{_GAP}\bmigrations?\b', re.IGNORECASE),
    re.compile(rf'\bmigrations?\b{_GAP}\b{_GENERIC_VERB}\b', re.IGNORECASE),
]


# "drop table" / "drop column" — table/column may be preceded by a noun
# ("drop the users table"). Exempted when forward-framed as a new migration.
_DROP_SCHEMA_PATTERN = re.compile(r'\bdrop\s+(?:the\s+)?[\w]*\s*(?:table|column)\b', re.IGNORECASE)


_MIGRATION_BLOCK_MSG = (
    'Destructive migration directive: migrations are forward-only — never '
    'delete/rewrite/re-emit/squash/consolidate an existing or applied migration; '
    'emit a NEW migration instead.'
)


_MIGRATION_WARN_MSG = (
    'Possible destructive migration directive: a destructive verb appears near '
    '"migration". If this targets an existing/applied migration, migrations are '
    'forward-only — emit a NEW migration instead.'
)


# The two messages above are the migration-related violations. Any other violation
# returned by lint_ticket_spec (e.g. the drop-table directive) is non-migration.
_MIGRATION_VIOLATION_MSGS = {_MIGRATION_BLOCK_MSG, _MIGRATION_WARN_MSG}


_MIGRATION_SAFETY_CONSTRAINT = (
    '⚠ MIGRATION SAFETY (auto-added by guardrail): Migrations are forward-only. '
    'Make this schema change with a NEW migration (e.g. `DeleteModel`/`AddField` '
    'via `makemigrations`). NEVER delete, rename, squash, or edit an existing/'
    'committed migration file, and never use `--fake` or hand-edit '
    '`django_migrations` — doing so breaks every environment that already applied '
    'those migrations (staging/prod fail with InconsistentMigrationHistory).'
)


def _migration_safety_note(violations: list[str]) -> str:
    """Build a non-blocking guardrail note from lint violations.

    Migration-related violations collapse into the single forward-only
    implementation constraint. Non-migration violations (e.g. drop-table) are
    surfaced verbatim as spec warnings. Returns '' when there's nothing to add.
    """
    lines: list[str] = []
    if any(v in _MIGRATION_VIOLATION_MSGS for v in violations):
        lines.append(_MIGRATION_SAFETY_CONSTRAINT)
    for v in violations:
        if v not in _MIGRATION_VIOLATION_MSGS:
            lines.append(f'⚠ SPEC WARNING: {v}')
    return '\n\n'.join(lines)


def _notes_with_guardrail(notes: str, what_to_do: str, acceptance_criteria: list) -> str:
    """Append the migration-safety guardrail note to `notes`, never duplicating a
    note already present. Non-blocking: callers create the ticket regardless."""
    blocks, warns = api.lint_ticket_spec(what_to_do, acceptance_criteria)
    note = _migration_safety_note(blocks + warns)
    base = notes or ''
    if not note or note in base:
        return base
    return f'{base}\n\n{note}'.strip() if base else note


def lint_ticket_spec(
    what_to_do: str, acceptance_criteria: list[str]
) -> tuple[list[str], list[str]]:
    """Destructive-directive lint, split by confidence.

    Returns (blocks, warns):
      - blocks: near-zero-false-positive destructive directives. Callers raise 400.
      - warns:  ambiguous hits worth surfacing. Callers note them, never 400.
    """
    blob = '\n'.join([what_to_do or ''] + [str(c) for c in (acceptance_criteria or [])])
    blocks: list[str] = []
    warns: list[str] = []

    blocked = (
        any(p.search(blob) for p in _BLOCK_HISTORY)
        or any(p.search(blob) for p in _BLOCK_FILE)
        or any(p.search(blob) for p in _BLOCK_ARTIFACT)
    )
    if blocked:
        blocks.append(_MIGRATION_BLOCK_MSG)
    elif any(p.search(blob) for p in _WARN_BARE):
        warns.append(_MIGRATION_WARN_MSG)

    if _DROP_SCHEMA_PATTERN.search(blob) and 'new migration' not in blob.lower():
        blocks.append(
            'Destructive schema directive: dropping a table/column that holds data is '
            'irreversible — express schema changes as a NEW forward migration.'
        )

    return blocks, warns


def _build_raw_markdown(ticket: DevToolsTicket) -> str:
    prereqs = ticket.prerequisites or []
    if prereqs:
        prereqs_block = '\n'.join(f'  - {p}' for p in prereqs)
    else:
        prereqs_block = '  []'

    criteria_lines = '\n'.join(f'- [ ] {c}' for c in (ticket.acceptance_criteria or []))

    return (
        f'---\n'
        f'id: {ticket.id}\n'
        f'agent: {ticket.agent}\n'
        f'type: {ticket.type}\n'
        f'status: {ticket.status}\n'
        f'prerequisites:\n'
        f'{prereqs_block}\n'
        f'---\n'
        f'\n'
        f'## What to do\n'
        f'{ticket.what_to_do}\n'
        f'\n'
        f'## Acceptance criteria\n'
        f'{criteria_lines}\n'
        f'\n'
        f'## Notes\n'
        f'{ticket.notes}'
    )


def _latest_pr_urls():
    """The newest PR a ticket's runs opened, as a subquery: a board lists every ticket at once."""
    return Subquery(
        RunJob.objects.filter(ticket=OuterRef('pk'))
        .exclude(pr_url='')
        .order_by('-completed_at', '-id')
        .values('pr_url')[:1]
    )


def _ticket_to_row(ticket: DevToolsTicket, facts: dict | None = None) -> TicketRow:
    """`facts` is `delivery.run_facts` for the whole list being served; one ticket asks
    for its own."""
    from . import delivery

    if facts is None:
        facts = delivery.run_facts([ticket])
    fact = facts.get(ticket.id) or delivery.Facts()
    if hasattr(ticket, 'latest_pr_url'):
        pr_url = ticket.latest_pr_url
    else:
        pr_url = (
            ticket.run_jobs.exclude(pr_url='')
            .order_by('-completed_at', '-id')
            .values_list('pr_url', flat=True)
            .first()
        )
    return TicketRow(
        id=ticket.id,
        project_id=ticket.project_id,
        agent=ticket.agent,
        type=ticket.type,
        status=ticket.status,
        prerequisites=ticket.prerequisites or [],
        what_to_do=ticket.what_to_do,
        acceptance_criteria=ticket.acceptance_criteria or [],
        notes=ticket.notes or '',
        raw_markdown=_build_raw_markdown(ticket),
        started_at=ticket.started_at.isoformat() if ticket.started_at else None,
        conversation_id=ticket.conversation_id,
        runner_branch=ticket.runner_branch or '',
        last_cost_usd=ticket.last_cost_usd,
        last_turns=ticket.last_turns,
        last_run_note=ticket.last_run_note or '',
        review_note=ticket.review_note if ticket.status == 'done' else '',
        held_reason=ticket.held_reason if ticket.status == 'queued' else '',
        stop_requested=ticket_stop.stop_requested(ticket),
        pr_url=pr_url or '',
        stream_id=ticket.stream_id,
        domain_tag=ticket.domain_tag or '',
        created_at=ticket.created_at.isoformat() if ticket.created_at else '',
        plan_id=ticket.plan_id or '',
        built_from_revision=ticket.built_from_revision,
        delivery_state=fact.state,
        delivery_note=fact.note,
        cost_basis=fact.cost_basis,
        delivery_failure_kind=fact.kind,
        delivery_server_text=fact.server_text,
        delivery_tried_name=fact.tried_name,
        delivery_pending_name=fact.pending_name,
    )


def _allocate_ticket_id(project, stream) -> str:
    """Mint the next display id for a lane off that lane's counter row (§2.1).

    Stream lane -> S{run_session.pk}-{seq:03d}; General lane (stream is None) ->
    G{project.pk}-{seq:03d}. RunSession.pk and Project.pk are global BigAutos, so two
    lanes can never share a prefix and the id is structurally globally unique against
    DevToolsTicket's global CharField PK — no cross-project max-scan, no prefix guessing.

    THE COUNTER ROW IS THE LOCK. select_for_update() on it serialises every allocator
    for that lane, so concurrent extractions in one stream get dense, gap-free ids
    instead of racing a read-then-max. The lock is held to the end of the enclosing
    transaction, which is why this runs in its OWN atomic() block: when the caller's
    INSERT savepoint rolls back on a PK collision, the bump survives and the retry
    reads an ADVANCED counter (the old per-prefix rescan re-derived the same colliding
    id five times and then 500'd forever).
    """
    with transaction.atomic():
        if stream is not None:
            row = RunSession.objects.select_for_update().get(pk=stream.pk)
            row.ticket_seq += 1
            row.save(update_fields=['ticket_seq'])
            # seq > 999 simply widens (S7-1000) — still inside max_length=20.
            return f'S{row.pk}-{row.ticket_seq:03d}'
        row = Project.objects.select_for_update().get(pk=project.pk)
        row.general_ticket_seq += 1
        row.save(update_fields=['general_ticket_seq'])
        return f'G{row.pk}-{row.general_ticket_seq:03d}'


def _create_ticket_with_unique_id(project, stream, *, max_retries=5, **fields):
    """Create a DevToolsTicket with a lane-allocated, globally-unique id.

    The counter makes a collision structurally impossible between two allocator calls,
    but a caller-supplied id (POST /tickets/ with an explicit `id`) can still have
    squatted on the value. Each INSERT runs in its own nested atomic() savepoint so the
    IntegrityError rolls back only the failed INSERT — the counter bump from
    _allocate_ticket_id sits in a sibling savepoint that already released, so the retry
    allocates a HIGHER id and heals. Any outer transaction the caller holds survives.
    """
    for attempt in range(max_retries):
        new_id = api._allocate_ticket_id(project, stream)
        try:
            with transaction.atomic():
                return DevToolsTicket.objects.create(
                    id=new_id, owner=project.owner, project=project, stream=stream, **fields
                )
        except IntegrityError:
            if attempt == max_retries - 1:
                raise
