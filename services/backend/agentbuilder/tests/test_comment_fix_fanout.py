"""Lane honesty after a per-item classify: which lanes run, and what an empty or a dead
one does.

An empty label's lane is SKIPPED cleanly (never a fake park) and stays skipped across a
resume; a classifier that cannot answer fails loudly; and a reply step whose every post
fails (`on_failure: continue`) does not stop the sibling lane."""

import json
from unittest.mock import patch

from ..integrations.github import GitHubClient
from ..models import Connection, NodeRun, WorkflowDefinition, WorkflowRun
from ..pr_comments_harness import (
    _CLASSIFY_ALL_INVALID,
    _CLASSIFY_ALL_VALID,
    _CLASSIFY_RAW,
    _OPTIONS,
    _Base,
    _gh,
)
from ..run_builder import approve_definition_gate, run_definition


class _LanesBase(_Base):
    """fetch → classify, then two lanes: invalid comments go to a reply gate, every
    severity converges on one step."""

    def setUp(self):
        super().setUp()
        Connection.objects.create(
            project=self.project,
            owner=self.user,
            integration='anthropic',
            name='a',
            secret_config={'api_key': 'x'},
        )

    def _definition(self):
        return WorkflowDefinition.objects.create(
            owner=self.user,
            project=self.project,
            name='lanes-wf',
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
                {'id': 'valid', 'type': 'read', 'config': {'cfg': {'capability': 'later'}}},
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
                {'source': 'classify', 'target': 'valid', 'branch': 'critical'},
                {'source': 'classify', 'target': 'valid', 'branch': 'major'},
                {'source': 'classify', 'target': 'valid', 'branch': 'minor'},
            ],
        )

    def _run(self, classify_raw=_CLASSIFY_RAW):
        with (
            _gh(),
            patch('agentbuilder.run_builder._llm_classify_items', return_value=classify_raw),
        ):
            return run_definition(
                self._definition(),
                owner=self.user,
                project=self.project,
                trigger_payload={'pr_number': 8},
            )


class FanOutSkipTests(_LanesBase):
    def test_all_invalid_skips_the_valid_lane(self):
        run = self._run(classify_raw=_CLASSIFY_ALL_INVALID)
        self.assertEqual(
            run.node_runs.get(node_id='replygate').status, NodeRun.Status.AWAITING_APPROVAL
        )
        classify_out = run.node_runs.get(node_id='classify').outputs
        self.assertEqual(classify_out['branches'], ['invalid'])
        self.assertEqual(
            classify_out['counts'], {'invalid': 2, 'critical': 0, 'major': 0, 'minor': 0}
        )
        with patch.object(GitHubClient, 'reply_to_review_comment', return_value={'id': 1}) as rc:
            run = approve_definition_gate(
                run, 'replygate', approved_indices=[0, 1], project=self.project
            )
        run.refresh_from_db()
        self.assertEqual(run.status, WorkflowRun.Status.DONE)
        self.assertEqual(rc.call_count, 2)
        self.assertEqual({c.args[2] for c in rc.call_args_list}, {101, 102})
        rows = run.node_runs.filter(node_id='valid')
        self.assertEqual(rows.count(), 1)
        self.assertEqual(rows.get().status, NodeRun.Status.SKIPPED)

    def test_all_valid_skips_the_reply_lane(self):
        """Two severity labels both route into the one step: it runs once, and the reply
        gate never parks."""
        with patch.object(GitHubClient, 'reply_to_review_comment') as rc:
            run = self._run(classify_raw=_CLASSIFY_ALL_VALID)
        self.assertEqual(run.status, WorkflowRun.Status.DONE)
        self.assertEqual(
            run.node_runs.get(node_id='classify').outputs['branches'], ['critical', 'minor']
        )
        self.assertEqual(run.node_runs.get(node_id='valid').status, NodeRun.Status.DONE)
        rc.assert_not_called()
        for nid in ('replygate', 'replyinvalid'):
            rows = run.node_runs.filter(node_id=nid)
            self.assertEqual(rows.count(), 1, nid)
            self.assertEqual(rows.get().status, NodeRun.Status.SKIPPED, nid)

    def test_classify_without_key_fails_loudly(self):
        Connection.objects.filter(integration='anthropic').delete()
        with _gh():
            run = run_definition(
                self._definition(),
                owner=self.user,
                project=self.project,
                trigger_payload={'pr_number': 8},
            )
        self.assertEqual(run.status, WorkflowRun.Status.FAILED)
        self.assertIn('Anthropic key', run.error)

    def test_classify_garbage_reply_fails_loudly(self):
        run = self._run(classify_raw='not json')
        self.assertEqual(run.status, WorkflowRun.Status.FAILED)
        self.assertIn('valid JSON', run.error)


class ReplyInvalidOnFailureTests(_LanesBase):
    """A reply step whose every post fails carries `on_failure: continue`, so the run
    is not failed by it and the sibling lane still runs."""

    def test_total_reply_failure_does_not_stop_the_run(self):
        run = self._run()
        self.assertEqual(run.status, WorkflowRun.Status.AWAITING_APPROVAL)
        with patch.object(
            GitHubClient, 'reply_to_review_comment', side_effect=RuntimeError('502 from GitHub')
        ):
            run = approve_definition_gate(
                run, 'replygate', approved_indices=[0], project=self.project
            )
        run.refresh_from_db()
        self.assertEqual(run.node_runs.get(node_id='replyinvalid').status, NodeRun.Status.FAILED)
        self.assertEqual(run.node_runs.get(node_id='valid').status, NodeRun.Status.DONE)
        self.assertEqual(run.status, WorkflowRun.Status.HANDLED)
