"""A project's rules are one rules.md outside any repo: a person edits it within the limit, and
every turn that can change the project's files gets it in its instructions.

    infra/scripts/backend_tests_sqlite.sh devtools.tests.test_rules_file
"""

import tempfile
from unittest import mock

from django.contrib.auth.models import User
from django.db import connection
from django.db.migrations.executor import MigrationExecutor
from django.test import TestCase, TransactionTestCase, override_settings, tag

from .. import agents_box, rules_file
from ..factories import mkproject, mkproject_at
from ..models import Agent, Project, ProjectRulebook
from .test_workspace_agents import Case, _box
from .test_workspace_agents_2 import _turn

RULES = '## Tests\n- Keep tests beside the code.\n- Use pnpm, never npm.'
LOGIN = mock.patch.object(agents_box.agents_login, 'for_box', return_value={'provider': 'endpoint'})


@tag('desktop')
class TheFile(TestCase):
    def test_it_lives_under_the_root_by_project_and_reads_empty_when_absent(self):
        self.assertEqual(rules_file.read(991), '')
        rules_file.write(991, RULES)
        self.assertEqual(rules_file.path(991), rules_file.root() / '991' / 'rules.md')
        self.assertEqual(rules_file.read(991), RULES + '\n')
        rules_file.remove(991)
        self.assertEqual(rules_file.read(991), '')

    def test_a_rule_is_a_bullet(self):
        self.assertEqual(rules_file.count(RULES), 2)

    def test_over_the_limit_says_by_how_much(self):
        self.assertEqual(rules_file.too_long('x' * rules_file.LIMIT), '')
        self.assertIn('6,001 of 6,000', rules_file.too_long('x' * 6001))


@tag('desktop')
class ThePage(TestCase):
    def setUp(self):
        self.user = User.objects.create_user('r_u', 'r@t.com', 'pw')
        self.client.force_login(self.user)
        self.project = mkproject(name='acme', owner=self.user, rulebook_enabled=True)
        self.rb = ProjectRulebook.objects.create(project=self.project, scan_state='ready')
        self.url = f'/api/devtools/projects/{self.project.id}/rulebook/'

    def patch(self, text):
        return self.client.patch(self.url, {'text': text}, content_type='application/json')

    def test_a_save_replaces_the_file_and_the_page_reads_it_back(self):
        res = self.patch(RULES)
        self.assertEqual(res.status_code, 200, res.content)
        self.assertEqual(rules_file.read(self.project.id), RULES + '\n')
        body = self.client.get(self.url).json()
        self.assertEqual((body['text'], body['limit']), (RULES + '\n', rules_file.LIMIT))

    def test_a_save_over_the_limit_is_refused_and_changes_nothing(self):
        self.patch(RULES)
        res = self.patch('x' * (rules_file.LIMIT + 1))
        self.assertEqual(res.status_code, 400)
        self.assertIn('Shorten it to save', res.json()['detail'])
        self.assertEqual(rules_file.read(self.project.id), RULES + '\n')

    def test_no_edit_while_a_scan_is_about_to_replace_the_file(self):
        ProjectRulebook.objects.filter(pk=self.rb.pk).update(scan_state='scanning')
        self.assertEqual(self.patch(RULES).status_code, 409)


@tag('desktop')
class TheInstructions(Case):
    def setUp(self):
        super().setUp()
        self.ws.default_box = _box(self.ws, 'default')
        self.ws.save(update_fields=['default_box'])
        self.project = mkproject(name='P', owner=self.user)
        rules_file.write(self.project.id, RULES)

    def text(self, **fields):
        body = {'instructions': 'Do the job', **fields}
        agent = Agent.objects.get(pk=self.create(**body).json()['id'])
        turn = _turn(agent)
        turn.work.params = {'turn_id': turn.id}
        with LOGIN:
            return agents_box.spec(turn.work)['agent']['instructions']

    def test_a_turn_that_can_change_the_projects_files_gets_the_rules(self):
        text = self.text(project_id=self.project.id, tools=['read', 'edit'])
        self.assertIn('## Project rules\n', text)
        self.assertIn('- Keep tests beside the code.', text)

    def test_a_workstream_turn_gets_the_rules(self):
        from .. import workstream_chat

        turn = _turn(workstream_chat.builder(self.project, self.user))
        turn.work.params = {'turn_id': turn.id}
        with LOGIN:
            text = agents_box.spec(turn.work)['agent']['instructions']
        self.assertIn('## Project rules\n', text)
        self.assertIn('- Use pnpm, never npm.', text)

    def test_a_turn_that_only_reads_does_not(self):
        self.assertNotIn('## Project rules', self.text(project_id=self.project.id, tools=['read']))

    def test_an_agent_outside_a_project_does_not(self):
        self.assertNotIn('## Project rules', self.text(tools=['read', 'write']))

    def test_a_project_with_the_rulebook_off_does_not(self):
        Project.objects.filter(pk=self.project.pk).update(rulebook_enabled=False)
        text = self.text(project_id=self.project.id, tools=['bash'])
        self.assertNotIn('## Project rules', text)


@tag('desktop')
class TheMigration(TransactionTestCase):
    BEFORE = [('devtools', '0217_drop_tickets_and_runner')]
    AFTER = [('devtools', '0218_rules_in_a_file')]

    def migrate(self, target):
        executor = MigrationExecutor(connection)
        executor.loader.build_graph()
        executor.migrate(target)
        return executor.loader.project_state(target).apps

    def tearDown(self):
        executor = MigrationExecutor(connection)
        executor.migrate(executor.loader.graph.leaf_nodes())

    @override_settings(PROJECT_RULES_ROOT=tempfile.mkdtemp(prefix='varic-rules-m-'))
    def test_each_projects_scanned_and_own_rules_land_in_its_file(self):
        apps = self.migrate(self.BEFORE)
        Rulebook = apps.get_model('devtools', 'ProjectRulebook')
        user = User.objects.create_user('m_u', 'm@t.com', 'pw')
        both = mkproject_at(self.BEFORE[0], name='Both', owner=user)
        empty = mkproject_at(self.BEFORE[0], name='Empty', owner=user)
        Rulebook.objects.create(project_id=both.pk, system_md='- Scanned rule.', user_md='- Mine.')
        Rulebook.objects.create(project_id=empty.pk)

        self.migrate(self.AFTER)

        self.assertEqual(rules_file.read(both.pk), '- Scanned rule.\n\n- Mine.\n')
        self.assertEqual(rules_file.read(empty.pk), '')
