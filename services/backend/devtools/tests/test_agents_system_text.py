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

    def test_an_agent_with_nothing_to_check_is_not_told_to_check_the_project(self):
        self.assertNotIn(agents_box.GROUNDED, self.text())

    def test_an_agent_on_a_project_or_a_repo_is(self):
        project = mkproject(name='P', owner=self.user, execution_mode='cloud')
        self.assertIn(agents_box.GROUNDED, self.text(project_id=project.id))
        self.assertIn(agents_box.GROUNDED, self.text(name='Repo', repos=['acme/web']))
