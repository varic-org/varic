"""What a step DECLARES it hands back, and how a consumer reads that declaration:
skill return shapes, the reviewer test, row hydration, and the classify output a
downstream node scopes itself to.

Lifted verbatim out of `run_builder.py` (2026-08-22 file-size paydown). Three of
these carry KEEP-IN-LOCKSTEP notes against the orchestrator twin; the notes moved
with the bodies they describe. `_as_dicts` is read through `rb` (see rb_ns.py)
rather than imported by value, because run_builder is the address the suite's
patches land on — the same rule `exec_gate.py` follows for the same name.
"""

from . import shapes
from .rb_ns import rb


def _skill_returns(project, skill_ids) -> list:
    """The declared output fields of the given skills, flattened.

    A skill declares what it hands back as a JSON array of "field" / "field:type" strings.
    An empty declaration means plain text — which is what every skill authored before the
    shape language says, and what most steps need.
    (KEEP IN LOCKSTEP with orchestrator/workflow_store.skill_returns.)"""
    if not skill_ids:
        return []
    from .models import skills_for

    out = []
    for row in skills_for(project).filter(id__in=[int(s) for s in skill_ids]):
        out.extend(row.returns or [])
    return out


def _declares_findings(fields) -> bool:
    """Whether a set of declared fields makes a step a REVIEWER.

    This replaces sniffing the input for a `diff` key. The declaration is the only signal:
    a step reviews because its skill says it returns findings, never because something
    upstream happened to emit a particular key name.
    (KEEP IN LOCKSTEP with orchestrator/workflow_store.declares_findings.)"""
    return any(str(f).split(':')[0].strip() == shapes.FINDINGS_KEY for f in (fields or []))


def _hydrate_named_rows(got, cfg) -> int:
    """Replace NAMES a step returned with the ROWS its input already held. Returns how
    many items were hydrated.

    Configured as `hydrate_from: '<list on the input>.<key field>'`, e.g. `files.path`.
    For every item of the returned container that carries a list of names under the same
    field, the matching rows are attached — and any text they carry is concatenated in
    the order the step chose.

    WHY THIS IS NOT THE MODEL'S JOB: a step that sorts a change into groups is making a
    judgement, but MOVING the payload is not. Asking the model to copy the text back would
    make it retype a diff, and a retyped diff has different line numbers — which is where
    review comments land. It would be a correctness bug dressed as a prompt.
    (KEEP IN LOCKSTEP with orchestrator/workflow_engine._hydrate_named_rows.)"""
    spec = str(cfg.get('hydrate_from') or '').strip()
    if not spec or '.' not in spec:
        return 0
    field, key = spec.split('.', 1)
    rows = (cfg.get('input') or {}).get(field) if isinstance(cfg.get('input'), dict) else None
    if not isinstance(rows, list):
        return 0
    by_key = {str((r or {}).get(key)): r for r in rows if isinstance(r, dict)}
    done = 0
    for value in got.values():
        if not isinstance(value, list):
            continue
        for item in value:
            names = item.get(field) if isinstance(item, dict) else None
            if not isinstance(names, list) or not names:
                continue
            picked = [by_key[str(x)] for x in names if str(x) in by_key]
            if not picked:
                continue
            item[f'{field}_rows'] = picked
            for tf in ('diff', 'text', 'content'):
                parts = [r[tf] for r in picked if isinstance(r.get(tf), str)]
                if parts:
                    item[tf] = ''.join(parts)
            done += 1
    return done


def _skill_bodies(project, skill_ids):
    if not skill_ids:
        return []
    from .models import skills_for

    # Ordered, because these bytes are the front of a cached prompt prefix: an unordered
    # query renders two skills either way round and a shifted prefix never reads.
    rows = skills_for(project).filter(id__in=[int(s) for s in skill_ids]).order_by('id')
    return [f'## {s.name}\n{s.body}' for s in rows]


def _classified_output(run):
    """The per-item classify node's output on this run (the dict carrying
    `groups` + `group_order`), or None."""
    for nr in run.node_runs.all():
        for out in rb._as_dicts(nr.outputs or {}):
            if isinstance(out.get('groups'), dict):
                return out
    return None


def _addressed_items(classified):
    """The fix lane's scope: every classified group EXCEPT 'invalid', in the
    classify node's option order (the fix template orders critical→major→minor).
    Order comes from `group_order` (a list — jsonb round-trips scramble dict key
    order). Workflow-specific knowledge ('invalid' means the reply lane) lives
    HERE in the consumer — the classify node itself stays generic."""
    groups = classified.get('groups') or {}
    order = classified.get('group_order') or list(groups)
    return [
        it
        for label in order
        if label != 'invalid'
        for it in (groups.get(label) or [])
        if isinstance(it, dict)
    ]
