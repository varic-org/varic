"""The CLOUD PR-review path degrading HONESTLY (R12/R91).

Every degradation must be VISIBLE: either a FAILED node carrying an actionable message, or a
`note` in the node's `outputs` (which the run panel renders). `ctx.trace` does NOT count —
`_node_run_row` never exposes it, and that is exactly how a completely broken cloud run showed
four green nodes and posted nothing to the PR.

Mirrors services/orchestrator/tests/test_workflow_pr_review_*.py. The local engine shipped these
fixes first (#381), so for THIS path local is authoritative and the cloud is the mirror — an
inversion of the usual rule that the backend wins. Keep the two in lockstep.

R1 (docs/BUILDING_SMART_FEATURES.md): the review model is FAKED in every test here. This proves
the plumbing and the degradation wiring. It proves NOTHING about whether a real review is any
good, and must never be quoted as if it did.

Shared fixtures for the family. A LEAF: it imports nothing from its own family, so no
sibling can form a cycle, and it is not a `test_*` module, so Django's discovery never
collects it. `_Base` carries no test of its own, so binding it in every sibling — and in
test_concurrent_run_guard, which already did — adds nothing to the census.
"""

import json
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.test import TestCase

from devtools.factories import connection_rung, give_github

from .fixtures import project_for
from .models import Connection, Skill, WorkflowDefinition
from .review import Finding, ReviewResult
from .run_builder import run_definition

_DIFF = '--- a/v.py\n+++ b/v.py\n@@ -1,2 +1,3 @@\n a\n b\n+c\n'

_REVIEW = ReviewResult(
    summary='1 issue', findings=[Finding(body='IDOR', path='v.py', line=3, severity='critical')]
)
_CLEAN = ReviewResult(summary='looks good', findings=[])


class _Base(TestCase):
    def setUp(self):
        self.user = get_user_model().objects.create_user(username='dev', password='pw')
        self.project = project_for(self.user, name='varic', github_repo='o/r')
        # A step reviews because its SKILL declares it returns findings — not because a
        # `diff` key happened to arrive (BLOCKER-0). These fixtures used to lean on that
        # sniff: `skills: '[]'` plus a diff was enough to make a step a reviewer.
        # Selecting a declaring skill is what a real graph does, so the fixture does too.
        self.lens = Skill.objects.create(
            project=self.project,
            owner=self.user,
            name='Lens',
            body='review it',
            returns=['findings[]', 'file', 'line:number', 'severity:critical|warning|info'],
        )

    def _conn(self, integration, **secret):
        return Connection.objects.create(
            **connection_rung(self.project, integration),
            owner=self.user,
            integration=integration,
            name=integration,
            secret_config=secret,
        )

    def _credential(self, token='ghp_cred'):
        """The project's OWN credential — a connection row since Step 6b, where both
        secrets live. The helper keeps its name because what it means here is unchanged:
        this project acting as itself rather than as the shared bot."""
        return give_github(self.project, token, name='GitHub')

    def _read_wf(self, cfg):
        return WorkflowDefinition.objects.create(
            owner=self.user,
            project=self.project,
            name='wf',
            nodes=[
                {'id': 'start', 'type': 'trigger', 'config': {'cfg': {}}},
                {'id': 'read', 'type': 'read', 'config': {'cfg': cfg}},
            ],
            edges=[{'source': 'start', 'target': 'read'}],
        )

    def _review_wf(self):
        return WorkflowDefinition.objects.create(
            owner=self.user,
            project=self.project,
            name='review-wf',
            nodes=[
                {'id': 'start', 'type': 'trigger', 'config': {'cfg': {}}},
                {
                    'id': 'review',
                    'type': 'agent',
                    'config': {'cfg': {'skills': json.dumps([self.lens.id])}},
                },
                {'id': 'gate', 'type': 'gate', 'config': {'cfg': {}}},
            ],
            edges=[{'source': 'start', 'target': 'review'}, {'source': 'review', 'target': 'gate'}],
        )

    def _run(self, d, payload=None):
        return run_definition(
            d, owner=self.user, project=self.project, trigger_payload=payload or {}
        )

    def _paused(self, review=_REVIEW):
        """A run parked on a review gate with one proposal per finding."""
        with patch('agentbuilder.run_builder._review_diff', return_value=review):
            return self._run(self._review_wf(), {'diff': _DIFF, 'repo': 'o/r', 'number': 42})
