"""R41 classify node: the GENERIC per-item llm node the fix flow routes on.

The strict-JSON per-item contract and every salvage rule; the reserved routing labels
an option may not collide with (F2); and the single-label mode a plain llm node keeps,
unchanged, for every workflow that predates `items`."""

import json
from unittest.mock import patch

from django.test import TestCase

from ..contracts import NodeContext
from ..models import Connection, NodeRun, WorkflowDefinition, WorkflowRun
from ..pr_comments_harness import _OPTIONS, _Base
from ..run_builder import ClassifyExec, _parse_item_labels, run_definition


class ItemLabelParseTests(TestCase):
    """_parse_item_labels: the strict-JSON per-item contract + every salvage rule.
    Off-list/missing entries fall back to options[0] — the same drift rule the
    single-shot classifier uses, so the option order is the safety lever (the fix
    template puts 'invalid' first: drift lands in the human-reviewed reply gate)."""

    OPTS = _OPTIONS

    def test_contract_labels_every_item(self):
        raw = json.dumps(
            {
                'items': [
                    {'index': 0, 'label': 'critical', 'reason': 'Real bug.'},
                    {'index': 1, 'label': 'invalid', 'reason': 'Out of scope.'},
                ]
            }
        )
        labels, reasons = _parse_item_labels(raw, 2, self.OPTS)
        self.assertEqual(labels, ['critical', 'invalid'])
        self.assertEqual(reasons, ['Real bug.', 'Out of scope.'])

    def test_fenced_json_is_tolerated(self):
        raw = (
            '```json\n'
            + json.dumps(
                {
                    'items': [
                        {'index': 0, 'label': 'critical', 'reason': 'Real bug.'},
                    ]
                }
            )
            + '\n```'
        )
        labels, _ = _parse_item_labels(raw, 1, self.OPTS)
        self.assertEqual(labels, ['critical'])

    def test_missing_entry_falls_back_to_first_option(self):
        raw = json.dumps({'items': [{'index': 1, 'label': 'minor', 'reason': 'x'}]})
        labels, reasons = _parse_item_labels(raw, 2, self.OPTS)
        self.assertEqual(labels, ['invalid', 'minor'])
        self.assertEqual(reasons, ['', 'x'])

    def test_off_list_label_falls_back_to_first_option(self):
        raw = json.dumps({'items': [{'index': 0, 'label': 'catastrophic'}]})
        labels, _ = _parse_item_labels(raw, 1, self.OPTS)
        self.assertEqual(labels, ['invalid'])

    def test_case_and_substring_salvage(self):
        raw = json.dumps(
            {
                'items': [
                    {'index': 0, 'label': 'Critical'},
                    {'index': 1, 'label': 'label: MAJOR!'},
                ]
            }
        )
        labels, _ = _parse_item_labels(raw, 2, self.OPTS)
        self.assertEqual(labels, ['critical', 'major'])

    def test_blank_reason_defaults_empty(self):
        raw = json.dumps({'items': [{'index': 0, 'label': 'minor'}]})
        _, reasons = _parse_item_labels(raw, 1, self.OPTS)
        self.assertEqual(reasons, [''])

    def test_garbage_raises_value_error(self):
        with self.assertRaises(ValueError):
            _parse_item_labels('not json', 1, self.OPTS)


class SingleModeRegressionTests(_Base):
    """A plain llm node (no cfg `items`) keeps EXACTLY today's behavior: one label
    for the whole input, scalar `branch` routing — existing workflows unaffected."""

    def _definition(self):
        return WorkflowDefinition.objects.create(
            owner=self.user,
            project=self.project,
            name='single',
            nodes=[
                {'id': 'start', 'type': 'trigger', 'config': {'cfg': {}}},
                {
                    'id': 'triage',
                    'type': 'llm',
                    'config': {'cfg': {'options': json.dumps(['good', 'bad'])}},
                },
                {'id': 'onbad', 'type': 'read', 'config': {'cfg': {'capability': 'later'}}},
            ],
            edges=[
                {'source': 'start', 'target': 'triage'},
                {'source': 'triage', 'target': 'onbad', 'branch': 'bad'},
            ],
        )

    def test_scalar_outcome_and_branch_routing(self):
        Connection.objects.create(
            project=self.project,
            owner=self.user,
            integration='anthropic',
            name='a',
            secret_config={'api_key': 'x'},
        )
        with patch('agentbuilder.run_builder._llm_classify', return_value='bad'):
            run = run_definition(self._definition(), owner=self.user, project=self.project)
        self.assertEqual(run.status, WorkflowRun.Status.DONE)
        out = run.node_runs.get(node_id='triage').outputs
        self.assertEqual(out, {'outcome': 'bad', 'branch': 'bad'})  # no per-item keys
        self.assertNotEqual(run.node_runs.get(node_id='onbad').status, NodeRun.Status.SKIPPED)

    def test_no_key_fails_the_step_by_name_instead_of_guessing_the_first_option(self):
        run = run_definition(self._definition(), owner=self.user, project=self.project)
        self.assertEqual(run.status, WorkflowRun.Status.FAILED)
        self.assertEqual(run.node_runs.get(node_id='triage').status, NodeRun.Status.FAILED)


class ReservedLabelTests(_Base):
    """F2: per-item classify emits its options as `branches` the executor fans out
    on, so an option colliding with a reserved routing label ('failure' / '✓')
    would silently misroute. Reject it honestly; single-mode is unaffected."""

    def _ctx(self, options):
        return NodeContext(
            node_id='classify',
            node_type='llm',
            config={'options': json.dumps(options), 'items': [{'body': 'x'}]},
            inputs={},
        )

    def test_failure_option_fails_honestly(self):
        with self.assertRaises(ValueError) as cm:
            ClassifyExec(self.project).run(self._ctx(['failure', 'bug']))
        self.assertIn('reserved', str(cm.exception))
        self.assertIn('failure', str(cm.exception))

    def test_check_mark_option_fails_honestly(self):
        with self.assertRaises(ValueError) as cm:
            ClassifyExec(self.project).run(self._ctx(['✓', 'bug']))
        self.assertIn('reserved', str(cm.exception))

    def test_normal_options_still_classify(self):
        Connection.objects.create(
            project=self.project,
            owner=self.user,
            integration='anthropic',
            name='a',
            secret_config={'api_key': 'x'},
        )
        raw = json.dumps({'items': [{'index': 0, 'label': 'bug', 'reason': 'r'}]})
        with patch('agentbuilder.run_builder._llm_classify_items', return_value=raw):
            out = ClassifyExec(self.project).run(self._ctx(['bug', 'feature']))
        self.assertEqual(out['branches'], ['bug'])

    def test_single_mode_reserved_option_is_untouched(self):
        """No `items` binding → single-label classify; reserved names are NOT
        rejected there (they don't become fan-out branches)."""
        Connection.objects.create(
            project=self.project,
            owner=self.user,
            integration='anthropic',
            name='a',
            secret_config={'api_key': 'x'},
        )
        ctx = NodeContext(
            node_id='c',
            node_type='llm',
            config={'options': json.dumps(['failure', 'ok']), 'input': 'x'},
            inputs={},
        )
        with patch('agentbuilder.run_builder._llm_classify', return_value='ok'):
            out = ClassifyExec(self.project).run(ctx)
        self.assertEqual(out, {'outcome': 'ok', 'branch': 'ok'})
