"""The per-mark ledger: the only writer of `ExtensionVerdict`.

Rows are born PENDING when a build is queued (`create_pending`), settled by the run's
reported results (`record_mark_results`), and anything the run never reported becomes the
visible state NO_OUTCOME.
"""

from ..models import ExtensionVerdict

NO_OUTCOME_REASON = 'the run finished without reporting this mark'


def create_pending(build, ref: str, *, mode: str = '', route_id: str = '', route_path: str = ''):
    """One mark's seat in the ledger, born PENDING at queue time.

    `ref` is `extension_ingest.entry_ref` — the ONE name the 202, the routes and this
    table agree on.
    """
    return ExtensionVerdict.objects.create(
        build=build,
        packet_id=str((build.packet or {}).get('build_id') or build.build_id)[:64],
        entry_id=ref,
        route_id=route_id[:64],
        route_path=(route_path or '')[:500],
        mode=mode[:32],
        decision=ExtensionVerdict.Decision.PENDING,
    )


def record_mark_results(build, results, *, no_outcome_reason: str = NO_OUTCOME_REASON) -> dict:
    """The coding run reported; settle the ledger, then refresh every audit surface.

    `results` is `[{key, outcome: 'placed'|'could_not_place', sha?, reason?}]`. A result
    naming a mark this build does not hold is counted in the return value and otherwise
    ignored — agent output is data, not schema. Afterwards any row still PENDING flips to
    NO_OUTCOME: a run that finished without reporting a mark is a visible bug, never a
    silent drop. `no_outcome_reason` lets a caller that KNOWS why nothing was reported say
    so instead of the default "the run finished without reporting" line.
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
    return {
        'placed': placed,
        'could_not_place': could_not,
        'no_outcome': no_outcome,
        'ignored': unknown,
    }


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
                'reason': row.outcome_reason,
                'commit': row.commit_sha,
            }
        )
    return out
