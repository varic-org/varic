"""Migration 0164: a conversation holding the old Claude default or a short alias follows the
project default; one a person pointed at a real model keeps it.

Run: infra/scripts/backend_tests.sh devtools.tests.test_0164_conversation_model
"""

import importlib

from django.apps import apps as django_apps
from django.contrib.auth.models import User
from django.test import TestCase, tag

from devtools.factories import mkproject
from devtools.models import DevToolsConversation

migration = importlib.import_module('devtools.migrations.0164_conversation_model_project_default')


@tag('desktop')
class ConversationModelMigrationTest(TestCase):
    def setUp(self):
        user = User.objects.create_user('conv', 'conv@test.com', 'pw')
        project = mkproject(owner=user, name='P', github_repo='o/r')
        self.ids = {
            m: DevToolsConversation.objects.create(
                owner=user, project=project, workspace=project.workspace, model=m
            ).pk
            for m in (
                'claude-haiku-4-5-20251001',
                'haiku',
                'claude-haiku-4-5',
                'sonnet',
                'gpt-5.6-terra',
            )
        }

    def _models(self):
        got = dict(DevToolsConversation.objects.values_list('pk', 'model'))
        return {m: got[pk] for m, pk in self.ids.items()}

    def test_the_old_default_and_every_alias_become_the_project_default(self):
        migration.forwards(django_apps, None)
        self.assertEqual(
            self._models(),
            {
                'claude-haiku-4-5-20251001': '',
                'haiku': '',
                'claude-haiku-4-5': '',
                'sonnet': '',
                'gpt-5.6-terra': 'gpt-5.6-terra',
            },
        )

    def test_reverse_puts_the_old_default_back(self):
        migration.forwards(django_apps, None)
        migration.backwards(django_apps, None)
        self.assertEqual(self._models()['haiku'], 'claude-haiku-4-5-20251001')
        self.assertEqual(self._models()['gpt-5.6-terra'], 'gpt-5.6-terra')
