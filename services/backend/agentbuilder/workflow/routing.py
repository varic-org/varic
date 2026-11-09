"""Conditional routing: which edges a node's result follows, and why a node did not run.

`run_workflow` decides WHETHER to execute a node by asking whether any incoming edge
reached it. That question is three pure functions — read a node's selection out of its
outputs, test one edge against that selection, and explain a node that no edge reached.
None of them touch the database or the run, so they live apart from the graph walk.

(KEEP IN LOCKSTEP with orchestrator/workflow_engine.py's twins of the same names.)
"""


def _selected_of(outputs):
    """A node's routing selection: `branches` (a LIST of labels — parallel
    fan-out, several labeled paths taken at once) wins over the scalar `branch`.
    A REPEATED step's outputs are a list of per-item results and carry no single
    selection — routing is a property of the step, not of one item.
    (KEEP IN LOCKSTEP with orchestrator/workflow_engine._selected_of.)"""
    if not isinstance(outputs, dict):
        return None
    branches = outputs.get('branches')
    if isinstance(branches, (list, tuple)):
        return list(branches)
    return outputs.get('branch')


# The routing labels the executor owns — they carry meaning in _edge_follows and
# must never be reused as a user-chosen classify option/branch name (a collision
# would silently misroute). Classify validates against this same set so the two
# can't drift.
RESERVED_EDGE_LABELS = ('failure', '✓')


def _edge_follows(edge_branch, selected):
    """Should an edge be followed, given the node's selected branch?

    Reserved labels: 'failure' follows ONLY when the node failed and was routed
    (selected == 'failure'); '✓' is the builder's explicit success outlet and
    follows on any success. A LIST selection (multi-branch fan-out from a
    successful node) follows unlabeled/'✓' edges plus every labeled edge whose
    label is in the list — 'failure' edges never follow (the node succeeded).
    Otherwise the original rule: unlabeled edges follow on success, labeled
    edges follow when the node selected their label.
    """
    if isinstance(selected, (list, tuple)):
        if edge_branch == 'failure':
            return False
        return edge_branch in (None, '✓') or edge_branch in selected
    if selected == 'failure':
        return edge_branch == 'failure'
    return edge_branch in (None, '✓', selected)


def _skip_reason(edges_in, context, not_reached):
    """WHY a node did not run, in one line naming the decision that ended its path.

    Unreached nodes were marked SKIPPED with nothing else, so a run whose condition took
    the `no` branch read as "it all ran" while half of it had not — and the run is
    legitimately `done`, so the status could not tell you either. The reason names the
    upstream node, the branch it selected and that node's own `output` line, and it
    composes: a node skipped because ITS predecessor was skipped carries that node's
    reason too, so any skipped node is attributable back to the decision.

    The reason lands on the node's TRACE **and on its outputs** — `{'not_reached': reason}`
    — and outputs is the load-bearing copy: the run-detail row does not expose `trace`, so
    a reason written only there is invisible in the run panel. It resurrects nothing: a
    node skipped in an earlier segment stays skipped (`done_ids -= skipped_ids`), so its
    edges never replay. The one thing it costs is right here — on resume those outputs ARE
    replayed into the binding context, so a reader that takes them for a RESULT reports the
    skipped node as having decided something. This function reads the marker back as what
    it is, which is why a post-resume skip still says "`x` did not run" and not "`x`
    selected 'no branch', so the edge labelled None was not followed".

    (KEEP IN LOCKSTEP with orchestrator/workflow_engine._skip_reason.)
    """
    if not edges_in:
        return 'no incoming edge reached this node'
    parts = []
    for e in edges_in:
        src = e['source']
        prior = context.get(src)
        # This segment's skips live in `not_reached`; a PRIOR segment's are only in the
        # replayed outputs, under the same key. Same fact, two places to read it from.
        why = not_reached.get(src) or (isinstance(prior, dict) and prior.get('not_reached'))
        if why:
            parts.append(f'`{src}` did not run ({why})')
            continue
        if src in context:
            out = context[src] if isinstance(context[src], dict) else {}
            selected = _selected_of(out)
            chose = ', '.join(selected) if isinstance(selected, list) else (selected or 'no branch')
            said = out.get('output') if isinstance(out.get('output'), str) else ''
            parts.append(
                f'`{src}` selected {chose!r}, so the edge labelled '
                f'{e.get("branch")!r} was not followed' + (f' — {said}' if said else '')
            )
        else:
            parts.append(f'`{src}` did not run')
    # Capped: a long chain composes reasons, and a trace event is read by a human.
    reason = '; '.join(parts)
    return reason if len(reason) <= 500 else reason[:499] + '…'
