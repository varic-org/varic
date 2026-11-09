"""Shared fixtures for the fix-PR-comments family (R41). A LEAF: it imports nothing
from its own family, so no sibling can form a cycle, and it is not a `test_*` module,
so Django's discovery never collects it.

Hermetic: every GitHub call is patched at the GitHubClient method level (the same seam
test_builder_review uses); the classifier is patched at _llm_classify_items (per-item)
/ _llm_classify (single); the coding run is completed by hand and resumed via
resume_workflow_from_run, exactly as devtools.complete_job would.

Neither `_Base` nor `_FixFlowBase` carries a test of its own, so binding them in every
sibling that needs them adds nothing to the census."""

import json
from contextlib import contextmanager
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.test import TestCase

from devtools.models import DevToolsTicket, Run, RunJob

from .fixtures import project_for
from .integrations.github import GitHubClient
from .models import Connection, WorkflowDefinition, WorkflowRun
from .run_builder import approve_definition_gate, run_definition
from .tasks import resume_workflow_from_run

_META = {
    'state': 'open',
    'merged': False,
    'html_url': 'https://github.com/o/r/pull/8',
    'head': {'ref': 'feature-x', 'repo': {'full_name': 'o/r'}},
    'base': {'ref': 'main', 'repo': {'full_name': 'o/r'}},
}
_COMMENTS = [
    {'id': 101, 'user': 'rev', 'path': 'a.py', 'line': 3, 'body': 'null check', 'html_url': 'c1'},
    {'id': 102, 'user': 'rev', 'path': 'b.py', 'line': 9, 'body': 'rename this', 'html_url': 'c2'},
]
_DIFF = 'diff --git a/a.py b/a.py\n+x\n'
_COMPARE = {
    'files': [
        {'filename': 'a.py', 'additions': 2, 'deletions': 1, 'patch': '@@ -1 +1,2 @@\n+fixed'}
    ],
    'commits': [{'sha': 'abcdef123456', 'commit': {'message': 'fix: null check\n\nlong body'}}],
}
C1, C2 = _COMMENTS

# What the runner reports back as the branch it actually pushed. Production READS this
# column (exec_launch._outcome, GateExec._staging_branch), so the fixture must not make
# it derivable from the ticket id: a `codeagent/<id>` fixture keeps every assertion green
# on the day the read is replaced by a recompute, which is the drift this value exists to
# catch. Phase 3 makes the name the project's to choose anyway.
RUNNER_BRANCH = 'octocat/fix-pr-8-comments'

# classifier replies (the _llm_classify_items patch — the generic per-item
# contract, items indexed in fetch order): the standard split (101 critical,
# 102 invalid), plus all-valid and all-invalid variants for the fan-out tests.
_OPTIONS = ['invalid', 'critical', 'major', 'minor']
_CLASSIFY_RAW = json.dumps(
    {
        'items': [
            {'index': 0, 'label': 'critical', 'reason': 'Null deref is real.'},
            {'index': 1, 'label': 'invalid', 'reason': 'Renaming is out of scope here.'},
        ]
    }
)
_CLASSIFY_ALL_VALID = json.dumps(
    {
        'items': [
            {'index': 0, 'label': 'critical', 'reason': 'Null deref is real.'},
            {'index': 1, 'label': 'minor', 'reason': 'Cheap rename.'},
        ]
    }
)
_CLASSIFY_ALL_INVALID = json.dumps(
    {
        'items': [
            {'index': 0, 'label': 'invalid', 'reason': 'Already null-safe.'},
            {'index': 1, 'label': 'invalid', 'reason': 'Renaming is out of scope here.'},
        ]
    }
)


@contextmanager
def _gh(meta=None, comments=None):
    """Patch the GitHubClient reads the fetch node performs."""
    with (
        patch.object(GitHubClient, 'get_pr_meta', return_value=_META if meta is None else meta),
        patch.object(
            GitHubClient,
            'list_review_comments',
            return_value=_COMMENTS if comments is None else comments,
        ),
        patch.object(GitHubClient, 'get_pr_diff', return_value=_DIFF),
    ):
        yield


class _Base(TestCase):
    def setUp(self):
        User = get_user_model()
        self.user = User.objects.create_user(username='dev', password='pw')
        self.project = project_for(self.user, name='varic', github_repo='o/r')
        Connection.objects.create(
            workspace=self.project.workspace,
            owner=self.user,
            integration='github',
            name='g',
            secret_config={'token': 'ghp_x'},
        )


class _FixFlowBase(_Base):
    """Shared graph + park/resume helpers for the classify-and-route flow."""

    def setUp(self):
        super().setUp()
        Connection.objects.create(
            project=self.project,
            owner=self.user,
            integration='anthropic',
            name='a',
            secret_config={'api_key': 'x'},
        )

    _OBJECTIVE = (
        'Address these PR review comments, most severe first.\n'
        'Critical:\n{{ classify.groups_text.critical }}\n'
        'Major:\n{{ classify.groups_text.major }}\n'
        'Minor:\n{{ classify.groups_text.minor }}'
    )

    def _definition(self):
        # Mirrors seed_fix_demo (invalid-path edges first — see the seed's comment;
        # three severity edges converge on the one fix node).
        return WorkflowDefinition.objects.create(
            owner=self.user,
            project=self.project,
            name='fix-wf',
            nodes=[
                {'id': 'start', 'type': 'trigger', 'config': {'cfg': {}}},
                {
                    'id': 'fetch',
                    'type': 'read',
                    'config': {'cfg': {'integration': 'github', 'capability': 'pr.comments'}},
                },
                {
                    'id': 'classify',
                    'type': 'llm',
                    'config': {
                        'cfg': {
                            'options': json.dumps(_OPTIONS),
                            'items': '{{ fetch.comments }}',
                            'context': '{{ fetch.diff }}',
                        }
                    },
                },
                {
                    'id': 'fix',
                    'type': 'launch_run',
                    'config': {
                        'cfg': {
                            'objective': self._OBJECTIVE,
                            'delivery': {
                                'mode': 'branch',
                                'base_branch': '{{ fetch.head_branch }}',
                            },
                        }
                    },
                },
                {'id': 'gate', 'type': 'gate', 'config': {'cfg': {}}},
                {
                    'id': 'land',
                    'type': 'action',
                    'config': {'cfg': {'integration': 'github', 'capability': 'land_fix'}},
                },
                {
                    'id': 'reply',
                    'type': 'action',
                    'config': {'cfg': {'integration': 'github', 'capability': 'reply_comment'}},
                },
                {'id': 'replygate', 'type': 'gate', 'config': {'cfg': {}}},
                {
                    'id': 'replyinvalid',
                    'type': 'action',
                    'config': {
                        'cfg': {
                            'integration': 'github',
                            'capability': 'reply_comment',
                            'source': 'approved_proposals',
                            'on_failure': 'continue',
                        }
                    },
                },
            ],
            edges=[
                {'source': 'start', 'target': 'fetch'},
                {'source': 'fetch', 'target': 'classify'},
                {'source': 'classify', 'target': 'replygate', 'branch': 'invalid'},
                {'source': 'replygate', 'target': 'replyinvalid'},
                {'source': 'classify', 'target': 'fix', 'branch': 'critical'},
                {'source': 'classify', 'target': 'fix', 'branch': 'major'},
                {'source': 'classify', 'target': 'fix', 'branch': 'minor'},
                {'source': 'fix', 'target': 'gate'},
                {'source': 'gate', 'target': 'land'},
                {'source': 'land', 'target': 'reply'},
            ],
        )

    def _run(self, classify_raw=_CLASSIFY_RAW):
        d = self._definition()
        with (
            _gh(),
            patch('agentbuilder.run_builder._llm_classify_items', return_value=classify_raw),
        ):
            run = run_definition(
                d, owner=self.user, project=self.project, trigger_payload={'pr_number': 8}
            )
        self.assertEqual(run.status, WorkflowRun.Status.AWAITING_APPROVAL)
        return run

    def _parked_at_reply_gate(self):
        return self._run()  # standard split → the reply gate parks first

    def _complete_coding_run(self, run):
        """Complete the parked coding run (branch mode, no PR — correct for branch
        delivery) and resume. The invalid-path reply node posts during this resume
        (rc), then the fix gate parks (cmp = the real compare)."""
        ticket = DevToolsTicket.objects.get(id=f'WF-{run.id}-1')
        ticket.status = 'in_progress'
        ticket.runner_branch = RUNNER_BRANCH
        ticket.save()
        coding = Run.objects.create(owner=self.user, project=self.project, status=Run.Status.DONE)
        RunJob.objects.create(
            run=coding,
            ticket=ticket,
            owner=self.user,
            project=self.project,
            status=RunJob.Status.DONE,
        )
        with (
            patch.object(GitHubClient, 'compare', return_value=_COMPARE) as cmp,
            patch.object(GitHubClient, 'reply_to_review_comment', return_value={'id': 1}) as rc,
        ):
            resume_workflow_from_run(coding.id)
        run.refresh_from_db()
        return run, ticket, cmp, rc

    def _parked_at_fix_gate(self, reply_indices=(0,)):
        run = self._parked_at_reply_gate()
        run = approve_definition_gate(
            run, 'replygate', approved_indices=list(reply_indices), project=self.project
        )
        run.refresh_from_db()
        self.assertEqual(run.status, WorkflowRun.Status.AWAITING_APPROVAL)  # launch park
        run, ticket, cmp, rc = self._complete_coding_run(run)
        self.assertEqual(run.status, WorkflowRun.Status.AWAITING_APPROVAL)  # fix gate
        return run, ticket, cmp, rc
