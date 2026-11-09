"""A local project whose workspace has only a team key chats on it through the hosted proxy:
the turn goes to the pass's address with the pass, never to the vendor, and the roster says
which step each provider's key comes from.

    infra/scripts/backend_tests_sqlite.sh devtools.tests.test_team_chat
"""

from datetime import timedelta
from pathlib import Path
from unittest import skipUnless

from django.test import override_settings, tag
from django.utils import timezone

from llm_core.providers.tests.vendor_stub_harness import VendorStub

from .. import team_link
from ..models import Project
from .test_chat_all_models import CLAUDE, GPT, ON_DESKTOP, _Chat, shipped
from .test_local_box import _Create

PASS = 'vmp_' + 'c' * 40


def push(url, vendors=('anthropic', 'openai')):
    team_link.push(
        {'id': 7, 'name': 'Acme'},
        {
            'token': PASS,
            'prefix': PASS[:12],
            'vendors': list(vendors),
            'base_urls': dict.fromkeys(vendors, url),
            'expires_at': timezone.now() + timedelta(hours=1),
        },
        '',
    )


@skipUnless(ON_DESKTOP, 'the team step exists on the desktop profile only')
@tag('desktop')
@override_settings(BOX_RPC_TRANSPORT='inproc')
class ATeamOnlyWorkspace(_Chat, _Create):
    def setUp(self):
        super().setUp()
        team_link.forget()
        self.addCleanup(team_link.forget)
        (self.repo / 'README.md').write_text('hello from the folder\n')
        Path(self.tmp, 'outside.txt').write_text('outside\n')

    def make(self):
        res = self.create(repo_path=str(self.repo), harness_id='codex', model_access='api_key')
        return Project.objects.get(pk=res.json()['id'])

    def test_an_openai_turn_is_spent_at_the_proxy_on_the_pass(self):
        with VendorStub() as stub, shipped():
            push(stub.url)
            project = self.make()
            self.turn(project, GPT)
        self.assertEqual({s['key'] for s in stub.seen}, {PASS})

    def test_a_claude_turn_is_spent_at_the_proxy_on_the_pass(self):
        with VendorStub() as stub, shipped():
            push(stub.url)
            project = self.make()
            # The stub answers Messages unstreamed, so only where it went is under test here.
            b''.join(self.send(project, CLAUDE).streaming_content)
        self.assertEqual({s['key'] for s in stub.seen}, {PASS})

    def test_the_roster_names_each_providers_step_and_the_team(self):
        push('https://varic.example/llm/x')
        project = self.make()
        self.keys(project, openai='sk-oai-mine')
        project.ai_source = 'own'
        project.save()
        with shipped():
            roster = self.roster(project)
        self.assertEqual(roster['key_sources'], {'anthropic': 'team', 'openai': 'project'})
        self.assertEqual(roster['team_workspace'], {'id': 7, 'name': 'Acme'})

    def test_without_a_pass_there_is_no_team(self):
        project = self.make()
        with shipped():
            roster = self.roster(project)
        self.assertEqual((roster['key_sources'], roster['team_workspace']), ({}, None))
