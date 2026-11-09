"""The outer arc: an accepted packet becomes ONE evidence-rich coding run, with a
per-mark LEDGER that makes a silent drop structurally impossible.

THE RESOLVER IS GONE FROM THIS PATH (2026-08-27, EVIDENCE_THROUGH_PLAN §2). The
server-side model pass, the A/B/C band vocabulary, the band gate and the `ask` action
are not demoted — nothing in this arc calls them any more. Build `bld_mtbfv8s60` is why:
four marks in, one change out, three "skips" that read as green. A second, weaker judge
deciding whether the stronger agent may run is exactly R3/R4 from
`BUILDING_SMART_FEATURES.md`, and a silent skip is R5.

What replaces it:

  * **Every mark is attempted. Nothing is ever silently skipped.** The queue step writes
    one `ExtensionVerdict` LEDGER row per mark, `decision='pending'`, before anything
    else happens. The possible ends of a mark are a commit (`placed`), a visible
    "could not place — here is why", or `no_outcome` when the run finished without
    reporting it — a bug surfaced, never a mark swallowed. There is no quiet state.
  * **The coding agent resolves.** The objective (`extension_objective`) carries the raw
    evidence — note, page, selectors, measured px, duplicates — and the agent, which has
    the repo and real tools, finds the code. One envelope ticket (`EXT-<build_id>`), one
    run, one branch, one PR, one commit per mark, attributed by the `Varic-Mark` trailer.
  * **Status semantics:** infrastructure failures (cannot mint the stream or the
    envelope) RAISE, so a workflow node goes red. Outcome shortfalls — 3 of 4 placed —
    are ledger states, visible in the panel and the PR, never a red herring and never a
    green lie.

`answer_question()` below and `extension_questions` are KEPT, dormant: no code path
creates a question any more, but the endpoint and the amends-the-same-PR mechanism stay
so the decision is reversible.
"""

import logging

from django.db import transaction
from django.utils import timezone

from ..models import ExtensionBuild, ExtensionQuestion, ExtensionVerdict
from . import objective as extension_objective
from . import pr as extension_pr
from . import stream as extension_stream
from . import verdicts
from .ingest import entry_ref
from .trace import trace

logger = logging.getLogger('varic.devtools')


def _claim(build) -> bool:
    """ACCEPTED -> RUNNING as a conditional UPDATE. 0 rows ⇒ somebody else has it, and a
    second agent run on the same packet is a second PAID run, not a duplicate row."""
    return bool(
        ExtensionBuild.objects.filter(pk=build.pk, status=ExtensionBuild.Status.ACCEPTED).update(
            status=ExtensionBuild.Status.RUNNING, updated_at=timezone.now()
        )
    )


def _finish(build, status, reason: str = '') -> None:
    build.status = status
    build.failure_reason = reason
    build.pr_body = extension_pr.body_of(build)
    build.save(update_fields=['status', 'failure_reason', 'pr_body', 'updated_at'])
    extension_pr.stamp_audit_note(build)


def _routes_of(build) -> list:
    """Every page this build covers, in packet order.

    A build spans one ORIGIN and may span several PAGES of it: the designer marks up
    /pricing, walks to /demo in the same tab and marks again. Both ride one build,
    because one build is still one stream, one branch and one reused pull request.
    """
    return list(build.routes or []) or [{}]


def _page_by_entry(build, packet) -> dict:
    """The PATH each mark was made on, keyed by the ENTRY OBJECT.

    Built from `build.routes`, which the ingest computed by grouping entries on their own
    `page.path`. A mark the routes do not mention gets '' rather than a wrong page: naming
    the page the SESSION started on would be a confident lie, which is the exact bug that
    made marks stamp their own page in the first place.

    KEYED BY IDENTITY, not by `entry_id`, and that is not style. The routes name an entry
    the ingest's way (`extension_ingest.entry_ref`) and the packet parser names the same
    entry `''` whenever the client sent no usable id, so a lookup on `entry.entry_id`
    misses exactly the marks this arc was already losing. Position is the only thing the
    two ends still share; two nameless entries are equal dataclasses, so the key has to
    be the object.
    """
    by_ref = {}
    for route in _routes_of(build):
        path = route.get('path') or ''
        for entry_id in route.get('entry_ids') or []:
            by_ref[str(entry_id)] = path
    return {
        id(entry): by_ref.get(entry_ref(entry.entry_id, i), '')
        for i, entry in enumerate(packet.entries)
    }


def _route_by_entry(build, packet) -> dict:
    """`id(entry)` -> route_id, the same way `_page_by_entry` finds the path."""
    by_ref = {}
    for route in _routes_of(build):
        route_id = route.get('route_id') or ''
        for entry_id in route.get('entry_ids') or []:
            by_ref[str(entry_id)] = route_id
    return {
        id(entry): by_ref.get(entry_ref(entry.entry_id, i), '')
        for i, entry in enumerate(packet.entries)
    }


def _packet_of(build):
    from resolver_core import parse_packet

    return parse_packet(build.packet)


# ── THE STEPS ────────────────────────────────────────────────────────────────
# Each is callable on its own, from `run_build` below or from its own workflow node, and
# each reads what it needs from the DB rather than from the step before it.


def claim(build) -> bool:
    """ACCEPTED -> RUNNING, once. The whole pipeline is claimed by its FIRST step, not by
    each one: re-entering `queue` after a resume must not need a fresh claim, and must not
    be mistaken for a second paid run."""
    if not _claim(build):
        return False
    build.refresh_from_db()
    return True


def queue_step(build, opts: dict | None = None) -> dict:
    """Every mark becomes a PENDING ledger row; the whole build becomes ONE envelope
    ticket carrying the evidence objective.

    IT OWNS THE LEDGER'S BIRTH. A row per mark is written BEFORE the envelope is minted,
    so from the first moment a mark exists in the corpus it has a state — and
    `record_mark_results` can only ever settle states, never invent marks. That is what
    `test_a_mark_never_falls_between` now pins.

    INFRASTRUCTURE FAILURES RAISE — cannot parse into a stream, cannot mint the envelope
    — so the workflow node goes red and the build is finished FAILED by the caller.
    Anything about ONE mark never does: a mark whose payload defeats the objective
    renderer still ships as a minimal block (`extension_objective._fallback_block`).

    Idempotent: a re-entered run finds the rows and the envelope and re-stamps nothing.
    """
    branch = (opts or {}).get('branch') or ''
    packet = _packet_of(build)
    page_of = _page_by_entry(build, packet)
    route_of = _route_by_entry(build, packet)

    active = {id(e) for e in packet.active_entries()}
    marks = [
        (entry_ref(entry.entry_id, i), entry)
        for i, entry in enumerate(packet.entries)
        if id(entry) in active
    ]
    if not marks:
        # Nothing to build. No envelope is minted — a ticket with no marks would park
        # the delivery wait on a pull request that is never coming.
        logger.info('queue step: build %s carries no active marks', build.build_id)
        return {'queued': 0, 'marks': 0, 'ticket_id': ''}
    existing = set(ExtensionVerdict.objects.filter(build=build).values_list('entry_id', flat=True))
    rows = []
    for ref, entry in marks:
        if ref in existing:
            continue
        rows.append(
            verdicts.create_pending(
                build,
                ref,
                mode=entry.mode,
                route_id=route_of.get(id(entry), ''),
                route_path=page_of.get(id(entry), '') or entry.page_path,
            )
        )

    try:
        objective = extension_objective.compose(
            packet, page_of, default_page=build.page_url or build.page_path
        )
        ticket = extension_stream.mint_envelope(build, objective, branch)
    except Exception:
        # A whole-build infrastructure fact. The reason is recorded so the build stays
        # legible even if the caller's red status never lands, then the raise goes up.
        logger.exception('extension build %s could not queue its envelope', build.build_id)
        build.failure_reason = (
            'Varic could not queue this build for the coding agent. Nothing was changed; '
            'the marks are recorded and the build can be retried.'
        )
        build.save(update_fields=['failure_reason', 'updated_at'])
        raise

    stamped = ExtensionVerdict.objects.filter(build=build, ticket_id='').update(
        ticket_id=ticket.id, updated_at=timezone.now()
    )
    logger.info(
        'queue step: build %s -> %s mark(s) on envelope %s (%s new row(s), %s stamped)',
        build.build_id,
        len(marks),
        ticket.id,
        len(rows),
        stamped,
    )
    trace(
        '05',
        'arc.queued',
        build=build.build_id,
        ticket=ticket.id,
        marks=len(marks),
        pending_rows=len(rows),
        stamped=stamped,
    )
    return {'queued': len(marks), 'marks': len(marks), 'ticket_id': ticket.id}


def report_step(build) -> dict:
    """Compose the audit body and settle the build's status.

    The status is derived from whether a failure reason was recorded rather than passed
    in. Outcome shortfalls are NOT failures: a build whose ledger still says `pending`
    is a DONE build waiting on the runner, and the ledger — not the status — is what the
    panel and the PR body render per mark.
    """
    build.refresh_from_db()
    status = ExtensionBuild.Status.FAILED if build.failure_reason else ExtensionBuild.Status.DONE
    _finish(build, status, build.failure_reason)
    trace(
        '06',
        'arc.reported',
        build=build.build_id,
        status=build.status,
        reason=build.failure_reason or 'none',
    )
    return {'status': build.status, 'reason': build.failure_reason}


def run_build(build, opts: dict | None = None) -> None:
    """Claim, queue, report. Never raises into celery.

    The workflow path runs the same steps as nodes and lets a queue-step raise fail the
    node; THIS path is the fallback with no node to go red, so the raise is caught here
    and becomes a FAILED build with the reason `queue_step` recorded.
    """
    if not claim(build):
        return
    try:
        queue_step(build, opts or {})
    except Exception:
        logger.exception('extension build %s failed while queueing', build.build_id)
    report_step(build)


def answer_question(question, option_id: str, user) -> ExtensionQuestion:
    """The designer answered, hours or days later. The answer AMENDS THE SAME PR.

    DORMANT: nothing creates questions any more, but the endpoint stays so the decision
    is reversible. It mints a small amend ticket on the SAME stream — same branch, same
    reused PR, one more commit, carrying the mark's `Varic-Mark` trailer rule so the
    ledger can attribute the late commit exactly like an ordinary one.
    """
    from resolver_core import parse_packet

    build = question.build
    chosen = next((o for o in question.options if o.get('id') == option_id), None)
    if question.status != ExtensionQuestion.Status.OPEN or chosen is None:
        raise ValueError('That question is not open, or that is not one of its options.')

    packet = parse_packet(build.packet)
    entry = next((e for e in packet.entries if e.entry_id == question.entry_id), None)
    row = ExtensionVerdict.objects.filter(build=build, entry_id=question.entry_id).first()
    if entry is None or row is None:
        raise ValueError('The mark this question was about is no longer in the packet.')

    with transaction.atomic():
        ticket = extension_stream.queue_amend(
            build, entry, row.entry_id, chosen, amends=question.question_id
        )
        question.status = ExtensionQuestion.Status.ANSWERED
        question.answered_option_id = option_id
        question.answered_at = timezone.now()
        question.answered_by = user
        question.amend_ticket_id = ticket.id
        question.save(
            update_fields=[
                'status',
                'answered_option_id',
                'answered_at',
                'answered_by',
                'amend_ticket_id',
                'updated_at',
            ]
        )
        row.ticket_id = ticket.id
        row.human_agreed = True
        # The decision column means what was ACTUALLY done, and what was done is: asked,
        # answered, committed. ASKED is a historical state kept for exactly this row.
        row.decision = ExtensionVerdict.Decision.ASKED
        row.save(update_fields=['ticket_id', 'human_agreed', 'decision', 'updated_at'])
    build.pr_body = extension_pr.body_of(build)
    build.save(update_fields=['pr_body', 'updated_at'])
    extension_pr.stamp_audit_note(build)
    return question
