"""Rebuild a `resolver_core.Resolution` from the row that recorded it.

WHY THIS EXISTS. `run_build` used to hold the resolutions in memory and hand them straight
to the queueing and the ask-back, which is fine for one function and impossible for four
independent workflow steps: a step that can only be reached by the step before it, holding
a Python object the graph cannot carry, is not a reusable step. So each step reads the
persisted verdict instead, and this module is the inverse of `extension_verdicts.record`.

THE ROW IS THE SOURCE OF TRUTH, and that is a feature rather than a compromise. The corpus
was already the thing the design bet on (plan §8.5). Making the pipeline read it back means
a step cannot silently act on something the corpus does not record — if it is not in the
row, it did not happen, and the training set and the behaviour cannot drift apart.

DELIBERATELY PARTIAL. Only three things are ever read off a Resolution downstream —
`verdict.chosen` and `assessment.evidence_class` by `extension_stream.queue_change`, and
`verdict.candidates` by `extension_questions.build_question`. This rebuilds those and does
not pretend to rebuild the rest: `signals`, `steps` and `tool_calls` stay on the row where
the corpus wants them, and inventing a half-populated object that LOOKS whole is how a
caller ends up trusting a field nobody restored.

The DECISION is never recomputed here. `decision` was stamped when the band was computed;
re-deriving it from the class would be a second opinion about a one-way clamp, which is the
one thing `resolver_core.evidence` exists to prevent.
"""

from resolver_core import evidence as ev
from resolver_core.resolve import Resolution
from resolver_core.verdict import Candidate, CodeLocation, ResolutionVerdict

from ..models import ExtensionVerdict
from .ingest import entry_ref

#: Rows whose change is meant to be queued as code.
APPLY_DECISIONS = (ExtensionVerdict.Decision.APPLIED, ExtensionVerdict.Decision.APPLIED_FLAGGED)


def _location(data: dict) -> CodeLocation:
    return CodeLocation(
        path=data.get('path') or '',
        line=int(data.get('line') or 0),
        kind=data.get('kind') or 'unknown',
        symbol=data.get('symbol') or '',
    )


def resolution_of(row) -> Resolution:
    """One `ExtensionVerdict` row -> the Resolution the downstream steps read."""
    chosen = None
    if row.file_path:
        chosen = CodeLocation(
            path=row.file_path,
            line=int(row.line or 0),
            kind=row.location_kind or 'unknown',
        )
    verdict = ResolutionVerdict(
        packet_id=row.packet_id,
        entry_id=row.entry_id,
        route=row.route_path,
        mode=row.mode,
        candidates=[
            Candidate(
                location=_location(c),
                score=float(c.get('score') or 0.0),
                why=c.get('why') or '',
                step=int(c.get('step') or 0),
                chosen=bool(c.get('chosen')),
            )
            for c in (row.candidates or [])
            if isinstance(c, dict)
        ],
        chosen=chosen,
        evidence_class=row.evidence_class,
        band_action=row.band_action,
        evidence_reasons=list(row.evidence_reasons or []),
        model_class_report=row.model_class_report or None,
        model_downgraded=row.model_downgraded,
        question_asked=row.question_asked,
        refused=row.refused,
        refusal_reason=row.refusal_reason,
    )
    assessment = ev.Assessment(
        evidence_class=row.evidence_class,
        reasons=list(row.evidence_reasons or []),
        model_report=row.model_class_report or None,
        downgraded=row.model_downgraded,
    )
    return Resolution(verdict=verdict, assessment=assessment)


def pairs_for(build, packet) -> list:
    """(entry, resolution, row) for every recorded mark of `build`, in packet order.

    Ordered by the PACKET rather than by row id because the PR body and the ticket both
    read as a list of the designer's marks, and a designer who marked three things top to
    bottom should not be shown them in whatever order the resolver happened to finish.

    Callers PARTITION ON `resolution.applies`, never on the decision column, and the
    difference is not pedantry. `applies` is `chosen is not None and not (refused or
    class C)`; `decision` is mapped from `band_action` alone, so a verdict that was banded
    apply-silently but never chose a location is APPLIED in the column and NOT applying in
    fact. Splitting on the column would hand that mark to the queue, which would then try
    to write a ticket against an empty path. Every input to `applies` is restored above,
    so calling it here returns exactly what it returned in the resolver.

    PAIRED ON THE REF, which is what `extension_verdicts` keyed the row on. Both sides used
    to read the packet parser's `entry_id`, which is `''` for every mark the client gave no
    usable id — so two nameless marks collapsed onto one dict key TWICE over, and both
    entries came back pointing at the same row. `queue_step` then ticketed one mark twice
    and left the other with no decision at all: the silent drop this module exists to make
    impossible, arriving through the pairing rather than through the filter.
    """
    rows = {r.entry_id: r for r in ExtensionVerdict.objects.filter(build=build)}
    out = []
    for i, entry in enumerate(packet.entries):
        row = rows.get(entry_ref(entry.entry_id, i))
        if row is not None:
            out.append((entry, resolution_of(row), row))
    return out
