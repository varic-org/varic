"""GateExec — lifted out of run_builder.py (2026-08-21 file-size paydown).

Reaches run_builder-level helpers through `rb` (see rb_ns.py): the tests patch
names on the run_builder module, and a by-value import would freeze them at
import time and leave those patches invisible.
"""

import json

from devtools import connection_scope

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
        # Fix gate: downstream of a launch_run whose upstream fetched PR comments —
        # park with ONE proposal showing the REAL fix diff (PR-head...staging).
        if isinstance(inp, dict) and 'ticket_id' in inp and 'run_status' in inp:
            proposal = self._fix_diff_proposal(ctx, inp)
            if proposal:
                raise rb.PauseSignal([proposal])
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
                # A gate marked require_approval MUST fail CLOSED: it is the human-in-
                # the-loop before a paid coding run, so empty/thin upstream can never
                # mean "proceed unapproved". Park with a best-effort summary instead.
                summary = rb._summarize(inp, 200) if inp not in (None, '') else 'Approve this run?'
                raise rb.PauseSignal([_checkpoint_proposal(summary or 'Approve this run?')])
            return {'proposals': []}
        raise rb.PauseSignal(
            [
                _checkpoint_proposal((json.dumps(p) if not isinstance(p, str) else p)[:200])
                for p in items[:25]
            ]
        )

    def _staging_branch(self, inp):
        """The branch the coding run pushed to — READ, never rebuilt from the ticket id.

        The launch node publishes it (`exec_launch._outcome`, off `ticket.runner_branch`);
        when it couldn't — a run that failed, or never pushed — the same column is the only
        answer, and an absent one is FATAL. Recomputing `codeagent/<id>` here used to paper
        over that: the fabricated ref compares clean, so the gate rendered a "no changes"
        card and a human approved a fix nobody could see. Branch names are about to become
        the project's to choose, which makes every such guess a wrong one."""
        staging = (inp.get('branch') or '').strip()
        if staging and staging != 'failure':
            return staging
        from devtools.models import DevToolsTicket

        tid = str(inp.get('ticket_id') or '')
        stored = (
            DevToolsTicket.objects.filter(id=tid, project=self.project)
            .values_list('runner_branch', flat=True)
            .first()
            or ''
        )
        stored = stored.strip()
        if not stored:
            raise rb.NodeFailure(
                f'fix gate has no branch to compare: ticket {tid or "?"} never recorded one '
                '(the coding run failed or pushed nothing). Showing a diff against a guessed '
                'branch name would render an empty change set as success.',
                kind='infra',
            )
        return stored

    def _fix_diff_proposal(self, ctx, inp):
        """One human-gate proposal showing the REAL fix diff (PR-head...staging
        compare) — approval is consent on the actual change, not a description of
        it. Payload capped honestly (per-file patches + file/commit counts, with a
        `truncated` flag). Returns None when this isn't a comment-fix flow."""
        fetch = None
        for nr in ctx.run.node_runs.all():
            for out in rb._as_dicts(nr.outputs or {}):
                if (
                    isinstance(out.get('comments'), list)
                    and out.get('head_branch')
                    and out.get('pr_number')
                ):
                    fetch = out
                    break
            if fetch:
                break
        if not fetch:
            return None
        repo, pr_number, head_branch = fetch['repo'], fetch['pr_number'], fetch['head_branch']
        staging = self._staging_branch(inp)
        conn = connection_scope.first(self.project, 'github')
        if conn is None:
            raise ValueError('fix gate needs a GitHub connection to show the real diff')
        cmp = self.github(str(conn.id)).client.compare(repo, head_branch, staging)
        raw_files = cmp.get('files') or []
        raw_commits = cmp.get('commits') or []
        files = [
            {
                'filename': f.get('filename'),
                'additions': f.get('additions', 0),
                'deletions': f.get('deletions', 0),
                'patch': (f.get('patch') or '')[: rb._PATCH_CAP],
                'patch_truncated': len(f.get('patch') or '') > rb._PATCH_CAP,
            }
            for f in raw_files[: rb._FILE_CAP]
        ]
        commits = [
            {
                'sha': (c.get('sha') or '')[:10],
                'message': ((c.get('commit') or {}).get('message') or '').split('\n')[0],
            }
            for c in raw_commits[: rb._FILE_CAP]
        ]
        additions = sum(f['additions'] for f in files)
        deletions = sum(f['deletions'] for f in files)
        truncated = (
            any(f['patch_truncated'] for f in files)
            or len(raw_files) > rb._FILE_CAP
            or len(raw_commits) > rb._FILE_CAP
        )
        # With a per-item classify upstream the fix addresses only the non-invalid
        # groups — show those (label-tagged, in option order: critical → major →
        # minor in the fix template) instead of everything fetched.
        card_comments = fetch['comments']
        classified = rb._classified_output(ctx.run)
        if classified is not None:
            card_comments = rb._addressed_items(classified)
        return {
            'integration': 'github',
            'capability': 'land_fix',
            'kind': 'fix_diff',
            'blast_radius': 'destructive',
            'summary': f'Land fix onto {head_branch} — {len(files)} file(s), +{additions}/-{deletions}',
            'params': {
                'repo': repo,
                'pr_number': pr_number,
                'head_branch': head_branch,
                'staging_branch': staging,
            },
            'target': {'repo': repo, 'pr_number': pr_number, 'head_branch': head_branch},
            'staging_branch': staging,
            'compare': {
                'files': files,
                'commits': commits,
                'additions': additions,
                'deletions': deletions,
                'truncated': truncated,
            },
            'comments': card_comments,
            'comments_truncated': bool(fetch.get('comments_truncated')),
        }
