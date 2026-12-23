"""`resolver_core.ResolutionVerdict` -> an `ExtensionVerdict` ROW. Plan §8.5, memo §3.4.

"Free-form prose is not a training set." `NodeRun.trace` is explicitly a free-form
execution trace, and a PR body is English — neither can answer "what is M2 for class C
marks where the framework hint was absent" without a parser nobody will write. So the
verdict is a typed row, written from the first packet, before any scorer exists to
consume it (plan §8.6: revisit the deterministic resolver only when there are logs).

This module is the ONLY writer of that table. Everything it stores is a straight
projection — no interpretation, no summarising — because the whole bet is that a
question we have not thought of yet can be asked of this corpus later.
"""

from ..models import ExtensionVerdict

# resolver_core band_action -> the decision actually taken. The `ask` row is written as
# ASKED optimistically and rewritten to SKIPPED by `mark_skipped`, which the queue step
# now calls for every mark it declined — so a row is never left claiming a question that
# nobody sent, and never left with no decision at all.
_DECISION = {
    'apply_silently': ExtensionVerdict.Decision.APPLIED,
    'apply_with_note': ExtensionVerdict.Decision.APPLIED_FLAGGED,
    'ask': ExtensionVerdict.Decision.ASKED,
}


def _candidate_rows(verdict) -> list:
    return [
        {
            'path': c.location.path,
            'line': c.location.line,
            'kind': c.location.kind,
            'symbol': c.location.symbol,
            'score': c.score,
            'why': c.why,
            'step': c.step,
            'chosen': c.chosen,
        }
        for c in verdict.candidates
    ]


class RouteVerdicts:
    """The rows one ROUTE wrote, keyed by the name the INGEST gave each mark — and the only
    way to write one.

    Holds those rows so the arc can attach the decision it subsequently took (a question
    that could not be delivered, a human’s answer) without re-querying, and so a caller can
    never attach an outcome to the wrong mark.

    WAS `DbVerdictSink`, which was itself the `seams.VerdictSink` and so recorded whatever
    `resolver_core` handed it. What resolver_core hands it is a verdict whose `entry_id` is
    `''` for every mark the client gave no usable string id (`resolver_core.packet.as_str`),
    and `''` was being used as an IDENTITY KEY. Two nameless marks in one packet wrote two
    rows under the same name, `self.rows` kept only the second, and `extension_rehydrate`
    paired both entries to it: one mark ticketed twice, the other left with no decision at
    all, in a corpus that claims to record every outcome. Seen on a live build.

    A mark’s one name is `extension_ingest.entry_ref` — the same rule that filled
    `routes[].entry_ids` — and only a caller walking the packet can compute it, because it
    needs the entry’s POSITION and the parser has thrown everything else away. So the ref
    is supplied HERE, at `for_mark`, and the object that comes back is the only thing with a
    `record` method. There is no way to reach the table without naming the mark first, which
    is what makes the routes, the rows and `sink.rows` agree BY CONSTRUCTION rather than by
    three modules independently remembering the same rule.
    """

    def __init__(self, build, route_id: str = '', route_path: str = ''):
        self.build = build
        self.route_id = route_id
        self.route_path = route_path
        self.rows: dict = {}

    def for_mark(self, ref: str):
        """A `seams.VerdictSink` that can only ever write the mark called `ref`."""
        return MarkSink(self, ref)


class MarkSink:
    """One mark’s seat at the table. `resolver_core.resolve_entry` calls `record` once."""

    def __init__(self, route, ref: str):
        self.route = route
        self.ref = ref

    def record(self, verdict) -> None:
        chosen = verdict.chosen
        row = ExtensionVerdict.objects.create(
            build=self.route.build,
            packet_id=verdict.packet_id,
            # THE REF, never `verdict.entry_id`. For a mark the client named they are the
            # same string; for one it did not, this is the only name the routes, the rows
            # and the packet entries can all still agree on. See the class above.
            entry_id=self.ref,
            route_id=self.route.route_id,
            route_path=self.route.route_path or verdict.route,
            mode=verdict.mode,
            evidence_class=verdict.evidence_class,
            band_action=verdict.band_action,
            decision=_DECISION.get(verdict.band_action, ExtensionVerdict.Decision.ASKED),
            file_path=(chosen.path if chosen else '')[:500],
            line=chosen.line if chosen else None,
            location_kind=chosen.kind if chosen else '',
            model_class_report=(verdict.model_class_report or '')[:64],
            model_downgraded=verdict.model_downgraded,
            candidates=_candidate_rows(verdict),
            signals=verdict.signals,
            evidence_reasons=verdict.evidence_reasons,
            question_asked=verdict.question_asked,
            refused=verdict.refused,
            refusal_reason=verdict.refusal_reason,
            steps=verdict.steps,
            tool_calls=verdict.tool_calls,
            saw_images=getattr(verdict, 'saw_images', 0),
        )
        self.route.rows[self.ref] = row


def mark_skipped(row, reason: str) -> None:
    """This mark did not become code, and here is why — the ONLY writer of SKIPPED.

    Was `mark_undeliverable`, and the rename is the point. It used to mean "nobody could be
    asked about this", which described the INSTALL; it now means "no change was made", which
    describes the MARK. The PR body counts skips off this decision and prints this note as
    the reason, so a mark declined without passing through here is a silent drop: not made,
    not reported, and sitting in the corpus as though it had been handled.
    """
    row.decision = ExtensionVerdict.Decision.SKIPPED
    row.question_asked = False
    row.note = reason
    row.save(update_fields=['decision', 'question_asked', 'note', 'updated_at'])


def record_answer(build, entry_id: str, agreed: bool) -> None:
    """The human answered. `human_agreed` is the label that makes this corpus a training
    set rather than a log — it is the only column no amount of replaying can reconstruct."""
    ExtensionVerdict.objects.filter(build=build, entry_id=entry_id).update(human_agreed=agreed)


# ── THE LEDGER (2026-08-27, EVIDENCE_THROUGH_PLAN §4) ────────────────────────
# The resolver is gone from the arc; what this table records now is each mark's OUTCOME.
# Rows are born PENDING at queue time (`create_pending`), settled by the coding run's
# reported results (`record_mark_results`), and anything the run never reported becomes
# the visible state NO_OUTCOME — a bug surfaced, never a mark swallowed.

NO_OUTCOME_REASON = 'the run finished without reporting this mark'

#: Terminal-or-pending states a LEDGER row may hold. Historical rows keep the old ones.
LEDGER_STATES = (
    ExtensionVerdict.Decision.PENDING,
    ExtensionVerdict.Decision.PLACED,
    ExtensionVerdict.Decision.COULD_NOT_PLACE,
    ExtensionVerdict.Decision.NO_OUTCOME,
)


def create_pending(build, ref: str, *, mode: str = '', route_id: str = '', route_path: str = ''):
    """One mark's seat in the ledger, born PENDING at queue time.

    `ref` is `extension_ingest.entry_ref` — the ONE name the 202, the routes and this
    table agree on. No evidence columns are written: there is no resolver to write them,
    and the old ones stay as an unwritten historical corpus.
    """
    return ExtensionVerdict.objects.create(
        build=build,
        packet_id=str((build.packet or {}).get('build_id') or build.build_id)[:64],
        entry_id=ref,
        route_id=route_id[:64],
        route_path=(route_path or '')[:500],
        mode=mode[:32],
        evidence_class='',
        decision=ExtensionVerdict.Decision.PENDING,
    )


def record_mark_results(build, results, *, no_outcome_reason: str = NO_OUTCOME_REASON) -> dict:
    """The coding run reported; settle the ledger, then refresh every audit surface.

    `results` is the completion-payload contract:
    `[{key, outcome: 'placed'|'could_not_place', sha?, reason?}]`. A result naming a mark
    this build does not hold is logged in the return value and otherwise ignored — the
    runner relays agent output, and agent output is data, not schema. Afterwards any row
    still PENDING flips to NO_OUTCOME: a run that finished without reporting a mark is a
    visible bug, never a silent drop. `no_outcome_reason` lets a caller that KNOWS why
    nothing was reported say so — the 24h extension reaper names the offline runner
    instead of the default "the run finished without reporting" line.
    """
    from django.utils import timezone

    from . import pr as extension_pr

    rows = {r.entry_id: r for r in ExtensionVerdict.objects.filter(build=build)}
    placed = could_not = unknown = 0
    for item in results or []:
        if not isinstance(item, dict):
            unknown += 1
            continue
        row = rows.get(str(item.get('key') or ''))
        outcome = str(item.get('outcome') or '')
        if row is None or outcome not in ('placed', 'could_not_place'):
            unknown += 1
            continue
        if outcome == 'placed':
            row.decision = ExtensionVerdict.Decision.PLACED
            row.commit_sha = str(item.get('sha') or '')[:64]
            row.outcome_reason = ''
            placed += 1
        else:
            row.decision = ExtensionVerdict.Decision.COULD_NOT_PLACE
            row.outcome_reason = str(item.get('reason') or '').strip()[:2000]
            could_not += 1
        row.save(update_fields=['decision', 'commit_sha', 'outcome_reason', 'updated_at'])
    no_outcome = ExtensionVerdict.objects.filter(
        build=build, decision=ExtensionVerdict.Decision.PENDING
    ).update(
        decision=ExtensionVerdict.Decision.NO_OUTCOME,
        outcome_reason=no_outcome_reason,
        updated_at=timezone.now(),
    )
    build.pr_body = extension_pr.body_of(build)
    build.save(update_fields=['pr_body', 'updated_at'])
    extension_pr.stamp_audit_note(build)
    return {
        'placed': placed,
        'could_not_place': could_not,
        'no_outcome': no_outcome,
        'ignored': unknown,
    }


def find_build_for_stream(stream_id):
    """The build whose stream this is — how `complete_job` finds the ledger to stamp.

    One build is one stream, so at most one row answers; `.first()` guards a corrupted
    corpus rather than raising in the runner's completion path.
    """
    from ..models import ExtensionBuild

    if not stream_id:
        return None
    return ExtensionBuild.objects.filter(stream_id=stream_id).order_by('-id').first()


def _entries(build) -> dict:
    """The build's packet entries by mark key; {} when the stored packet cannot be read."""
    from resolver_core import parse_packet

    from .ingest import entry_ref

    try:
        packet = parse_packet(build.packet)
        return {entry_ref(e.entry_id, i): e for i, e in enumerate(packet.entries)}
    except Exception:
        return {}


def note_keys(build) -> set:
    """The keys of the marks the designer made as a note, not a change."""
    from .objective import note_only

    return {key for key, entry in _entries(build).items() if note_only(entry)}


def marks_for_status(build) -> list:
    """The ledger as the panel poll renders it: one `{key, mode, label, outcome, reason,
    commit}` per mark, in ledger (packet) order. `label` is the designer's own note, or
    the mark described (`extension_marks.describe`), truncated to ~80 chars."""
    from . import marks as extension_marks
    from .objective import note_only

    entries = _entries(build)
    out = []
    for row in build.verdicts.all():
        entry = entries.get(row.entry_id)
        label = ''
        if entry is not None:
            label = (entry.note or '').strip() or extension_marks.describe(entry)
        # A note left alone is what was asked: the panel draws it without a warning.
        noted = (
            entry is not None
            and note_only(entry)
            and row.decision == ExtensionVerdict.Decision.COULD_NOT_PLACE
        )
        out.append(
            {
                'key': row.entry_id,
                'mode': row.mode,
                'label': label[:80],
                'outcome': 'noted' if noted else row.decision,
                'reason': row.outcome_reason or (row.note or ''),
                'commit': row.commit_sha,
            }
        )
    return out
