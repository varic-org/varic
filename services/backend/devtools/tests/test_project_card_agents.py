"""The project card's agents line leaves off the app's own ready-to-chat General.

Run:
    infra/scripts/backend_tests.sh devtools.tests.test_project_card_agents
"""

import importlib

from django.apps import apps as django_apps
from django.contrib.auth.models import User
from django.test import TestCase

from ..api.core_projects import _project_out
from ..factories import mkproject
from ..models import Agent

GENERAL_WORDS = 'You are a helpful assistant for this project. Answer questions, and read its files when that helps.'


class CardAgentsTest(TestCase):
    def setUp(self):
        self.user = User.objects.create_user('u1', 'u1@t.com', 'pw')
        self.project = mkproject(owner=self.user, name='shop')
        self.ws = self.project.workspace

    def agent(self, name, **kw):
        return Agent.objects.create(workspace=self.ws, project=self.project, name=name, **kw)

    def test_the_built_in_general_is_left_off_the_card_but_not_the_delete_question(self):
        self.agent('General', template=Agent.GENERAL)
        self.agent('Reviewer')
        out = _project_out(self.project, self.user)
        self.assertEqual(out.card_agents, ['Reviewer'])
        self.assertEqual(out.agents, ['General', 'Reviewer'])

    def test_a_general_the_person_made_is_listed(self):
        self.agent('General')
        self.assertEqual(_project_out(self.project, self.user).card_agents, ['General'])

    def test_the_migration_marks_an_installs_existing_general_only(self):
        built_in = self.agent('General', instructions=GENERAL_WORDS)
        mine = self.agent('Helper', instructions=GENERAL_WORDS)
        importlib.import_module('devtools.migrations.0180_mark_general_agent').mark(
            django_apps, None
        )
        built_in.refresh_from_db()
        mine.refresh_from_db()
        self.assertEqual(built_in.template, Agent.GENERAL)
        self.assertEqual(mine.template, '')
