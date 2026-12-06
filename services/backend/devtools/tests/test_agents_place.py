"""Where a team agent runs, and what its box is handed.

  * a workspace with no box at all refuses a message by sentence: nothing would ever pick a
    queued turn up;
  * a trigger on such an agent is not lost in a server log: its turn fails, naming why, so the
    agent's activity says it;
  * a box that exists but is offline keeps its sentence, which now points at Boxes;
  * with the LLM proxy on, H8 hands the box a job token and Varic's base URL, never the key.

Run:
    infra/scripts/backend_tests.sh devtools.tests.test_agents_place
"""

import json

from django.contrib.auth.models import User
from django.test import TestCase, override_settings
from django.utils import timezone

from .. import agents, agents_box, agents_inbox, agents_place, llm_tokens
from ..factories import attach_box, mkproject, workspace_for
from ..models import Agent, AgentTurn, HostWork, ProjectCredential, WorkspaceCredential

Source = agents_inbox.Source


@override_settings(BOX_RPC_TRANSPORT='redis')
class NoBoxAtAll(TestCase):
    def setUp(self):
        self.user = User.objects.create_user('nb', 'nb@t.com', 'pw')
        self.ws = workspace_for(self.user)
        row, _ = WorkspaceCredential.objects.get_or_create(workspace=self.ws)
        row.extra_provider_keys = {'openrouter': 'sk-or-team'}
        row.save()
        self.agent = Agent.objects.create(
            name='Helper', workspace=self.ws, provider='openrouter', model='acme/m:free'
        )
        self.client.force_login(self.user)

    def test_a_message_is_refused_by_sentence(self):
        r = self.client.post(
            f'/api/agents/{self.agent.id}/turns/', {'prompt': 'hi'}, content_type='application/json'
        )
        self.assertEqual(r.status_code, 409, r.content)
        self.assertEqual(r.json()['detail'], agents_place.NO_BOX_YET)
        self.assertFalse(AgentTurn.objects.exists())

    def test_a_trigger_fails_its_turn_naming_why(self):
        turn = agents_inbox.post(Source.WEBHOOK, agent=self.agent, text='Do your job.').turn
        self.assertEqual((turn.status, turn.error), ('failed', agents_place.NO_BOX_YET))
        self.assertIsNone(turn.work_id)
        self.assertFalse(HostWork.objects.exists())

    def test_an_offline_box_points_at_boxes(self):
        attach = mkproject(owner=self.user, name='P', github_repo='o/r', execution_mode='cloud')
        attach_box(attach, work_kinds=['agents'], last_seen_at=None)
        with self.assertRaisesMessage(agents.Conflict, 'Workers'):
            agents_inbox.post(Source.APP, agent=self.agent, text='hi')


@override_settings(BOX_RPC_TRANSPORT='redis', PUBLIC_APP_URL='https://varic.test')
class TheBoxGetsNoKey(TestCase):
    def setUp(self):
        user = User.objects.create_user('pk', 'pk@t.com', 'pw')
        self.project = mkproject(name='P', owner=user, github_repo='o/r', execution_mode='cloud')
        cred = ProjectCredential(project=self.project)
        cred.extra_provider_keys = {'openrouter': 'sk-or-real'}
        cred.save()
        attach_box(self.project, work_kinds=['setup', 'agents'], last_seen_at=timezone.now())
        agent = Agent.objects.create(
            name='H', workspace=self.project.workspace, project=self.project,
            provider='openrouter', model='acme/m:free',
        )  # fmt: skip
        self.turn = agents_inbox.post(Source.APP, agent=agent, text='hi').turn

    def test_the_spec_holds_a_job_token_and_the_proxy_url(self):
        spec = agents_box.spec(self.turn.work)
        login = spec['login']
        self.assertTrue(login['llm_token'].startswith('vjt_'), login)
        self.assertEqual(
            login['llm_base_urls'], {'openrouter': 'https://varic.test/llm/openrouter/v1'}
        )
        self.assertNotIn('sk-or-real', json.dumps(spec, default=str))
        self.assertEqual(llm_tokens.resolve(login['llm_token']).host_work_id, self.turn.work_id)

    @override_settings(VARIC_BOX_LLM_PROXY=False)
    def test_with_the_proxy_off_the_key_is_served(self):
        self.assertEqual(agents_box.spec(self.turn.work)['login']['key'], 'sk-or-real')
