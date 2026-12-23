"""GateExec — lifted out of run_builder.py (2026-08-21 file-size paydown).

Reaches run_builder-level helpers through `rb` (see rb_ns.py): the tests patch
names on the run_builder module, and a by-value import would freeze them at
import time and leave those patches invisible.
"""

import json

from .agent_tools import (
    _TOOL_FILE_LIMIT,  # noqa: F401  (re-exported: read by the suite)
    MAX_TOOL_CALLS_PER_STEP,  # noqa: F401  (re-exported: read by the suite)
)

# Not `rb.NodeSpec`: a class body runs at import, where `rb` is a cycle.
from .contracts import NodeSpec
from .findings import (
    NO_ISSUES_NOTE,
    _checkpoint_proposal,
    _finding_proposal,
    _reply_proposal,
    collect_findings,
    no_pr_target_error,
)
from .llm import (
    _AGENT_DEFAULT_MODEL,  # noqa: F401  (re-exported: read by api_workflow + the suite)
    _AGENT_REVIEW_DEFAULT,  # noqa: F401  (re-exported: read by api_workflow + the suite)
    _CLASSIFY_MODEL,  # noqa: F401  (re-exported: read by api_workflow + the suite)
    _match_label,  # noqa: F401  (re-exported: the suite reaches it through this module)
)
from .rb_ns import rb


class GateExec:
    spec = NodeSpec(type='gate')

    def __init__(self, project=None, github=None):
        self.project = project
        self.github = github  # (connection_id) -> GitHubConnector

    def run(self, ctx):
        inp = ctx.config.get('input')
        # Reply gate: downstream of a per-item classify — one approvable proposal per
        # 'invalid' comment, each carrying the proposed reply (the classifier's per-item
        # reason). Approval posts nothing here; the downstream reply node posts the
        # approved ones. The 'invalid' semantics are this consumer's, not classify's.
        if (
            isinstance(inp, dict)
            and isinstance(inp.get('groups'), dict)
            and isinstance(inp['groups'].get('invalid'), list)
        ):
            invalid = [c for c in inp['groups']['invalid'] if isinstance(c, dict)]
            if not invalid:
                return {'proposals': [], 'note': 'no invalid comments — nothing to reply'}
            # PR identity comes from the fetch node's output on this run — the
            # generic classify output doesn't carry repo/pr_number forward.
            fetch = next(
                (
                    out
                    for nr in ctx.run.node_runs.all()
                    for out in rb._as_dicts(nr.outputs or {})
                    if isinstance(out.get('comments'), list) and out.get('pr_number')
                ),
                {},
            )
            repo, pr_number = fetch.get('repo'), fetch.get('pr_number')
            raise rb.PauseSignal([_reply_proposal(c, repo, pr_number) for c in invalid[:100]])
        # Review gate: one proposal per finding, carrying the structured fields the UI
        # renders as cards and approve_definition_gate aggregates into ONE GitHub review.
        # `collect_findings` walks a FAN-IN and a REPEATED step too ({lens_id: [results]});
        # requiring `inp['findings']` saw a shape it did not recognise, fell through to the
        # generic checkpoint and posted nothing — a green run that reviewed a PR and told
        # no one. Reachable on this plane the moment per-item repeat landed.
        collected, target = collect_findings(inp)
        if collected is None and ctx.run is not None:
            # Nothing review-shaped arrived on the wire. Look at the RUN instead: wiring
            # every producer into the gate just to let it see them gave it four incoming
            # edges spanning the canvas. `from_run` is what keeps the rescan from mistaking
            # the run's own INPUT for its product — see collect_findings.
            collected, target = collect_findings(
                [out for nr in ctx.run.node_runs.all() for out in rb._as_dicts(nr.outputs or {})],
                from_run=True,
            )
        if collected is not None:
            repo, number = target.get('repo'), target.get('number')
            # A clean PR ends the run DONE having posted nothing — indistinguishable from a
            # no-op unless it SAYS so. Note only, no failure: "no issues" is a correct
            # result. (Distinct from the generic empty-input gate return further down,
            # which test_classify_safety pins as a bare {'proposals': []} — leave it.)
            if not collected:
                return {'proposals': [], 'note': NO_ISSUES_NOTE}
            if not (repo and number):
                raise rb.NodeFailure(no_pr_target_error(len(collected)), kind='infra')
            raise rb.PauseSignal([_finding_proposal(f, repo, number) for f in collected[:50]])

        preview = inp.get('rows') if isinstance(inp, dict) and 'rows' in inp else inp
        items = preview if isinstance(preview, list) else ([preview] if preview is not None else [])
        require = str(ctx.config.get('require_approval', '')).strip().lower() in (
            'true',
            '1',
            'yes',
        )
        if not items:
            if require:
                # A gate marked require_approval MUST fail CLOSED: empty/thin upstream can
                # never mean "proceed unapproved". Park with a best-effort summary instead.
                summary = rb._summarize(inp, 200) if inp not in (None, '') else 'Approve this run?'
                raise rb.PauseSignal([_checkpoint_proposal(summary or 'Approve this run?')])
            return {'proposals': []}
        raise rb.PauseSignal(
            [
                _checkpoint_proposal((json.dumps(p) if not isinstance(p, str) else p)[:200])
                for p in items[:25]
            ]
        )
