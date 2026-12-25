"""The agent's own job leads its system text, labelled, and only an agent that works on code is
told to ground what it says in the project.

    infra/scripts/backend_tests.sh devtools.tests.test_agents_system_text
"""

from unittest import mock

from django.test import tag

from .. import agents_box
from ..factories import mkproject
from ..models import Agent
from .test_workspace_agents import Case, _box
from .test_workspace_agents_2 import _turn

LOGIN = mock.patch.object(agents_box.agents_login, 'for_box', return_value={'provider': 'endpoint'})


@tag('desktop')
class SystemTextTests(Case):
    def setUp(self):
        super().setUp()
        self.ws.default_box = _box(self.ws, 'default')
        self.ws.save(update_fields=['default_box'])

    def text(self, **fields):
        body = {'instructions': 'Write a nice quote', **fields}
        agent = Agent.objects.get(pk=self.create(**body).json()['id'])
        turn = _turn(agent)
        turn.work.params = {'turn_id': turn.id}
        with LOGIN:
            return agents_box.spec(turn.work)['agent']['instructions']

    def test_the_job_comes_first_under_its_own_heading(self):
        self.assertTrue(self.text().startswith('## Your job\nWrite a nice quote\n\n'))

    def test_an_agent_with_no_code_says_so_instead_of_checking_the_project(self):
        text = self.text()
        self.assertNotIn(agents_box.GROUNDED, text)
        self.assertIn(agents_box.NO_CODE, text)

    def test_a_project_with_no_repo_has_no_code_either(self):
        project = mkproject(name='P', owner=self.user)
        text = self.text(project_id=project.id)
        self.assertIn(agents_box.NO_CODE, text)
        self.assertNotIn(agents_box.GROUNDED, text)

    def test_an_agent_on_a_project_repo_or_its_own_repo_checks_the_project(self):
        project = mkproject(name='P', owner=self.user, github_repo='acme/web')
        for text in (self.text(project_id=project.id), self.text(name='Repo', repos=['acme/web'])):
            self.assertIn(agents_box.GROUNDED, text)
            self.assertNotIn(agents_box.NO_CODE, text)

    def test_a_project_with_no_repo_gets_no_naming_rules_for_git(self):
        self.ws.branch_template = '{type}/{ticket}-{slug}'
        self.ws.save(update_fields=['branch_template'])
        text = self.text(project_id=mkproject(name='P', owner=self.user).id)
        self.assertIn(agents_box.NO_CODE, text)
        self.assertNotIn('{type}/{ticket}-{slug}', text)
        repo = mkproject(name='R', owner=self.user, github_repo='acme/web')
        self.assertIn('{type}/{ticket}-{slug}', self.text(name='Two', project_id=repo.id))

    def test_an_agent_reading_its_own_repos_through_github_checks_them(self):
        gh = agents_box.agents_github
        with (
            mock.patch.object(gh, 'available', return_value=True),
            mock.patch.object(gh, 'team_meant_for', return_value=False),
        ):
            text = self.text(repos=['acme/outside'])
        self.assertIn("Your GitHub repositories (the github tool's repo): acme/outside", text)
        self.assertIn(agents_box.GROUNDED, text)
        self.assertNotIn(agents_box.NO_CODE, text)

    def test_a_project_in_a_folder_on_this_computer_checks_it(self):
        project = mkproject(name='P', owner=self.user)
        with mock.patch.object(agents_box.execution, 'folder', return_value='/Users/me/app'):
            text = self.text(project_id=project.id)
        self.assertIn(agents_box.GROUNDED, text)
        self.assertNotIn(agents_box.NO_CODE, text)

    def test_every_turn_is_told_to_keep_varic_internals_to_itself(self):
        project = mkproject(name='P', owner=self.user, github_repo='acme/web')
        self.assertIn(agents_box.INTERNALS, self.text())
        self.assertIn(agents_box.INTERNALS, self.text(name='Two', project_id=project.id))
