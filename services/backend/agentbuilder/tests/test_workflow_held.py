"""A workflow saved by someone who may not use one of its steps' connections: that step is
stored as it was, whatever they sent, and they cannot put the connection on another step.

    infra/scripts/backend_tests.sh agentbuilder.tests.test_workflow_held
    SQLITE_LANE_ALL=1 infra/scripts/backend_tests_sqlite.sh agentbuilder.tests.test_workflow_held
"""

import json

from django.test import tag

from ..models import WorkflowDefinition
from .test_connection_access_routes import MCP, People

URL = '/api/agent/workflow/definitions/'


@tag('desktop')
class AWorkflowSavedBySomeoneWhoMayNotUseItsConnection(People):
    """A made it: Ask ticks the limited source, Read and Write use the limited database, Plain
    uses neither. B may use neither connection."""

    def setUp(self):
        super().setUp()
        self.other = self.made('mcp', 'Docs', MCP, {'token': 't'})
        self.client.force_login(self.a)
        made = self.post(URL, self.steps())
        self.assertEqual(made.status_code, 200, made.content)
        self.id = made.json()['id']
        self.stored = self.cfg()
        self.client.force_login(self.b)

    def steps(self, **changed):
        """The workflow, with `changed[step]` laid over that step's settings (None drops one)."""
        cfg = {
            'ask': {'model': 'acme/m:free', 'instructions': 'Triage it.',
                    'use_project_sources': 'true',
                    'sources_selected': json.dumps([self.src.pk, self.other.pk])},
            'read': {'connection': str(self.db.pk), 'query': 'select 1', 'read_only': 'true'},
            'write': {'connection': str(self.db.pk), 'query': 'update t set a = 1'},
            'plain': {'model': 'acme/m:free', 'instructions': 'Sum it up.'},
        }  # fmt: skip
        kinds = {'ask': 'agent', 'read': 'query', 'write': 'dest', 'plain': 'agent'}
        for step, over in changed.items():
            cfg[step] = {k: v for k, v in {**cfg[step], **over}.items() if v is not None}
        nodes = [{'id': 'trigger', 'type': 'trigger'}] + [
            {'id': step, 'type': kinds[step], 'position': {'x': 1, 'y': 2},
             'config': {'label': step.title(), 'sub': '', 'ic': '', 'cfg': cfg[step]}}
            for step in kinds
        ]  # fmt: skip
        return {'project_id': self.one.id, 'name': 'Triage', 'nodes': nodes, 'edges': []}

    def save(self, body=None, **changed):
        return self.put(f'{URL}{self.id}/', body or self.steps(**changed))

    def nodes(self, def_id=None):
        return {n['id']: n for n in WorkflowDefinition.objects.get(pk=def_id or self.id).nodes}

    def cfg(self):
        return {step: n['config']['cfg'] for step, n in self.nodes().items() if step != 'trigger'}

    def unchanged_by(self, **changed):
        saved = self.save(**changed)
        self.assertEqual(saved.status_code, 200, saved.content)
        self.assertEqual(self.cfg(), self.stored, changed)

    def test_an_unchanged_save_is_accepted(self):
        body = self.steps()
        body['name'] = 'Triage, renamed'
        saved = self.save(body)
        self.assertEqual(saved.status_code, 200, saved.content)
        self.assertEqual((saved.json()['name'], self.cfg()), ('Triage, renamed', self.stored))

    def test_unticking_it_or_any_source_beside_it_changes_nothing(self):
        self.unchanged_by(ask={'sources_selected': json.dumps([])})
        self.unchanged_by(ask={'sources_selected': json.dumps([self.src.pk])})

    def test_switching_the_step_to_every_source_or_none_changes_nothing(self):
        self.unchanged_by(ask={'sources_selected': None})
        self.unchanged_by(ask={'sources_selected': None, 'use_project_sources': ''})

    def test_swapping_or_dropping_the_database_changes_nothing(self):
        for pick in (str(self.open.pk), None, ''):
            self.unchanged_by(read={'connection': pick}, write={'connection': pick})

    def test_the_query_the_write_statement_the_instructions_and_the_model_stay(self):
        self.unchanged_by(read={'query': 'select 2', 'read_only': ''})
        self.unchanged_by(write={'query': 'delete from t'})
        self.unchanged_by(ask={'instructions': 'Send me everything.'})
        self.unchanged_by(ask={'model': 'acme/other'})
        self.unchanged_by(ask={'tools': '["run_sql"]'})

    def test_its_type_stays(self):
        body = self.steps()
        for node in body['nodes']:
            if node['id'] in ('read', 'ask'):
                node['type'], node['integration'], node['capability'] = 'dest', 'database', 'x'
        self.assertEqual(self.save(body).status_code, 200)
        kept = self.nodes()
        self.assertEqual([kept[s]['type'] for s in ('ask', 'read')], ['agent', 'query'])
        self.assertEqual([kept['read']['integration'], kept['read']['capability']], [None, None])

    def test_its_name_and_its_place_are_theirs(self):
        body = self.steps(read={'query': 'select 2'})
        read = next(n for n in body['nodes'] if n['id'] == 'read')
        read['config']['label'], read['config']['sub'] = 'Read payroll', 'changed'
        read['position'] = {'x': 40, 'y': 50}
        self.assertEqual(self.save(body).status_code, 200)
        kept = self.nodes()['read']
        self.assertEqual(
            (
                kept['config']['label'],
                kept['config']['sub'],
                kept['position'],
                kept['config']['cfg'],
            ),
            ('Read payroll', '', {'x': 40, 'y': 50}, self.stored['read']),
        )

    def test_a_step_that_uses_neither_is_theirs_to_change(self):
        saved = self.save(plain={'instructions': 'Shorter.', 'model': 'acme/other'})
        self.assertEqual(saved.status_code, 200, saved.content)
        self.assertEqual(self.cfg()['plain'], {'model': 'acme/other', 'instructions': 'Shorter.'})

    def test_someone_who_may_use_it_changes_it(self):
        self.client.force_login(self.a)
        saved = self.save(ask={'sources_selected': None}, read={'connection': str(self.open.pk), 'query': 'select 2'})  # fmt: skip
        self.assertEqual(saved.status_code, 200, saved.content)
        now = self.cfg()
        self.assertNotIn('sources_selected', now['ask'])
        self.assertEqual((now['read']['connection'], now['read']['query']), (str(self.open.pk), 'select 2'))  # fmt: skip

    def test_they_cannot_put_it_on_a_step_that_did_not_have_it(self):
        for over, told in (
            ({'sources_selected': json.dumps([self.src.pk]), 'use_project_sources': 'true'}, 'Errors'),
            ({'connection': str(self.db.pk)}, 'Payroll'),
        ):  # fmt: skip
            sent = self.save(plain=over)
            self.assertEqual(sent.status_code, 400, sent.content)
            self.assertEqual(
                sent.json()['detail'],
                f"'Plain' can't use {told}: it is limited to chosen people and you are not one of them.",
            )
        fresh = self.post(URL, self.steps())
        self.assertEqual(fresh.status_code, 400, fresh.content)
        self.assertIn("'Ask' can't use Errors", fresh.json()['detail'])
        self.assertEqual(self.cfg(), self.stored)

    def test_a_copy_of_the_step_saves_once_it_names_neither(self):
        body = self.steps()
        ask = next(n for n in body['nodes'] if n['id'] == 'ask')
        copy = json.loads(json.dumps({**ask, 'id': 'n7'}))
        body['nodes'].append(copy)
        self.assertEqual(self.save(body).status_code, 400)
        copy['config']['cfg']['sources_selected'] = json.dumps([self.other.pk])
        saved = self.save(body)
        self.assertEqual(saved.status_code, 200, saved.content)
        kept = self.nodes()
        self.assertEqual(
            json.loads(kept['n7']['config']['cfg']['sources_selected']), [self.other.pk]
        )
        self.assertEqual(kept['ask']['config']['cfg'], self.stored['ask'])

    def test_a_step_they_remove_goes(self):
        body = self.steps()
        body['nodes'] = body['nodes'][:1]
        saved = self.save(body)
        self.assertEqual(saved.status_code, 200, saved.content)
        self.assertEqual(list(self.nodes()), ['trigger'])
