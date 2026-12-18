"""Cloud agents: a turn is box work, the box's frames are the thread, Stop and approvals ride
the beat, and a chat runs one turn at a time.

DB-GATED: Django TestCases needing Postgres.

Run:
    infra/scripts/backend_tests.sh devtools.tests.test_cloud_agents
"""

import os

import django

os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'config.settings')
django.setup()

from django.contrib.auth.models import User
from django.test import TestCase
from django.utils import timezone

from devtools.factories import attach_box, mkproject, workspace_for
from devtools.models import (
    Agent,
    AgentStep,
    AgentTurn,
    HostWork,
    ProjectCredential,
    WorkspaceMembership,
)


def _bearer(host):
    return {'HTTP_AUTHORIZATION': f'Bearer {host.bearer}'}


class AgentCase(TestCase):
    def setUp(self):
        self.user = User.objects.create_user('agents-u', 'a@t.com', 'pw')
        self.project = mkproject(
            name='P', owner=self.user, github_repo='o/r', execution_mode='cloud'
        )
        cred = ProjectCredential(project=self.project)
        cred.extra_provider_keys = {'openrouter': 'sk-or-test'}
        cred.save()
        self.box = attach_box(
            self.project, work_kinds=['setup', 'agents'], last_seen_at=timezone.now()
        )
        self.client.force_login(self.user)
        r = self.post('/api/agents/', {'name': 'Helper', 'project_id': self.project.id,
                                       'provider': 'openrouter', 'model': 'acme/m:free'})  # fmt: skip
        self.assertEqual(r.status_code, 200, r.content)
        self.agent = r.json()

    def post(self, url, body=None, **kw):
        return self.client.post(url, data=body or {}, content_type='application/json', **kw)

    def elsewhere(self, name):
        """An agent in another workspace this person is also in."""
        other = workspace_for(User.objects.create_user(f'ws-{name}', f'{name}@t.com', 'pw'))
        WorkspaceMembership.objects.create(
            workspace=other, user=self.user, status=WorkspaceMembership.Status.ACTIVE
        )
        return self.post('/api/agents/', {'name': name, 'workspace_id': other.id}).json()

    def turn(self, prompt='hi', session=None):
        body = {'prompt': prompt, **({'session': session} if session else {})}
        r = self.post(f'/api/agents/{self.agent["id"]}/turns/', body)
        self.assertEqual(r.status_code, 200, r.content)
        return r.json()

    def claim(self):
        r = self.client.get(
            '/api/devtools/host/next-work/?kinds=agents&protocol=2', **_bearer(self.box)
        )
        self.assertEqual(r.status_code, 200, r.content)
        return r.json()['work_id']

    def beat(self, work_id, seq, frames=(), ack=0):
        body = {'seq': seq, 'frames': list(frames), 'inbox_ack': ack}
        r = self.post(f'/api/devtools/host/work/{work_id}/progress/', body, **_bearer(self.box))
        self.assertEqual(r.status_code, 200, r.content)
        return r.json()

    def finish(self, work_id, **detail):
        body = {
            'ok': True,
            'detail': {'status': 'done', 'final': 'ok', 'usage': {'input': 3}, **detail},
        }
        r = self.post(f'/api/devtools/host/work/{work_id}/result/', body, **_bearer(self.box))
        self.assertEqual(r.status_code, 200, r.content)


class CloudAgentTests(AgentCase):
    def test_a_turn_runs_on_the_box_and_its_frames_are_the_thread(self):
        started = self.turn()
        work_id = self.claim()
        spec = self.client.get(
            f'/api/devtools/host/work/{work_id}/agent/', **_bearer(self.box)
        ).json()
        # A box is handed a job token on Varic's relay, never the key (R435).
        self.assertEqual(spec['login']['provider'], 'openrouter')
        self.assertTrue(spec['login']['llm_token'].startswith('vjt_'))
        self.assertNotIn('sk-or-test', str(spec))
        self.assertTrue(spec['prompt'].startswith('(Now: ') and spec['prompt'].endswith('\nhi'))
        self.assertEqual((spec['agent']['model'], spec['history']), ('acme/m:free', []))
        self.assertEqual(AgentTurn.objects.get(pk=started['turn_id']).status, 'running')
        self.beat(work_id, 1, [{'event': 'live', 'text': 'wri'},
                               {'event': 'step', 'kind': 'model_text', 'name': '', 'payload': {'text': 'ok'}}])  # fmt: skip
        self.beat(
            work_id, 1, [{'event': 'step', 'kind': 'model_text', 'name': '', 'payload': {}}]
        )  # a replay
        steps = self.client.get(f'/api/agents/turns/{started["turn_id"]}/steps/').json()
        self.assertEqual([s['kind'] for s in steps['steps']], ['model_text'])
        self.finish(work_id)
        turn = self.client.get(f'/api/agents/turns/{started["turn_id"]}/').json()
        self.assertEqual(
            (turn['status'], turn['final_text'], turn['usage']), ('done', 'ok', {'input': 3})
        )
        self.assertEqual(HostWork.objects.get(pk=work_id).state, 'done')
        # the next message carries the chat so far, for a box that has not held it
        self.turn('again', session=started['session'])
        spec = self.client.get(
            f'/api/devtools/host/work/{self.claim()}/agent/', **_bearer(self.box)
        ).json()
        self.assertEqual(spec['history'], [{'prompt': 'hi', 'final_text': 'ok'}])

    def test_the_box_gets_the_agent_s_memory_and_the_remember_tool(self):
        kept = {'MEMORY.md': 'Deploys on Friday.', 'skills/a/SKILL.md': 'steps'}
        Agent.objects.filter(pk=self.agent['id']).update(memory=kept)
        self.turn()
        work_id = self.claim()
        spec = self.client.get(
            f'/api/devtools/host/work/{work_id}/agent/', **_bearer(self.box)
        ).json()
        self.assertEqual(spec['memory'], kept)
        self.assertEqual(spec['varic_tools'][-1], 'memory')
        self.assertNotIn('memory_digest', spec)
        self.finish(work_id, memory={'MEMORY.md': 'ignored'})
        self.assertEqual(Agent.objects.get(pk=self.agent['id']).memory, kept)

    def test_a_chat_runs_one_turn_at_a_time(self):
        first = self.turn()
        second = self.turn('next', session=first['session'])
        self.assertTrue(second['queued'])
        self.assertIsNone(second['turn_id'])  # it waits as a message, not a run
        work_id = self.claim()
        self.finish(work_id)
        waiting = AgentTurn.objects.get(events=second['event_id'])
        self.assertIsNotNone(waiting.work_id)  # dispatched once the first settled

    def test_stop_and_approvals_ride_the_beat(self):
        started = self.turn()
        work_id = self.claim()
        self.client.get(f'/api/devtools/host/work/{work_id}/agent/', **_bearer(self.box))
        ask = {
            'event': 'step',
            'kind': 'approval',
            'name': 'bash',
            'payload': {'id': 'a1', 'text': 'git push', 'why': 'x'},
        }
        self.beat(work_id, 1, [ask])
        r = self.post('/api/agents/approvals/a1/', {'decision': 'allow', 'always': True})
        self.assertEqual(r.status_code, 200, r.content)
        inbox = self.beat(work_id, 2)['inbox']
        self.assertEqual((inbox[0]['approval'], inbox[0]['always']), ('a1', True))
        self.assertEqual(self.beat(work_id, 3, ack=inbox[0]['id'])['inbox'], [])
        turn = f'/api/agents/turns/{started["turn_id"]}/'
        self.assertFalse(self.client.get(turn).json()['stopping'])
        stopped = self.post(turn + 'cancel/').json()
        self.assertEqual((stopped['status'], stopped['stopping']), ('running', True))
        listed = self.client.get(f'/api/agents/{self.agent["id"]}/turns/').json()
        self.assertTrue(listed[0]['stopping'], 'every view says so')
        self.assertTrue(self.beat(work_id, 4)['cancel'])
        self.finish(work_id, status='cancelled', final='')
        self.assertEqual(AgentTurn.objects.get(pk=started['turn_id']).status, 'cancelled')
        self.assertFalse(self.client.get(turn).json()['stopping'])

    def test_no_live_box_is_refused_by_name(self):
        self.box.last_seen_at = None
        self.box.save(update_fields=['last_seen_at'])
        r = self.post(f'/api/agents/{self.agent["id"]}/turns/', {'prompt': 'hi'})
        self.assertEqual(r.status_code, 409)
        self.assertIn('worker', r.json()['detail'])

    def test_a_failed_start_says_why_in_the_thread(self):
        started = self.turn()
        work_id = self.claim()
        body = {'ok': False, 'error': 'Could not copy the repo.', 'error_kind': 'agent_failed'}
        self.post(f'/api/devtools/host/work/{work_id}/result/', body, **_bearer(self.box))
        turn = AgentTurn.objects.get(pk=started['turn_id'])
        self.assertEqual((turn.status, turn.error), ('failed', 'Could not copy the repo.'))
        self.assertTrue(AgentStep.objects.filter(turn=turn, kind='error').exists())

    def test_chats_list_rename_and_delete(self):
        started = self.turn()
        self.finish(self.claim())
        url = f'/api/agents/{self.agent["id"]}/sessions/'
        self.assertEqual(self.client.get(url).json()[0]['answer'], 'ok')
        r = self.client.patch(
            f'{url}{started["session"]}/', data={'title': 'Named'}, content_type='application/json'
        )
        self.assertEqual(r.json()['title'], 'Named')
        self.assertEqual(self.client.get(url + '?q=named').json()[0]['match'], 'Named')
        self.assertEqual(self.client.delete(f'{url}{started["session"]}/').status_code, 204)
        self.assertEqual(self.client.get(url).json(), [])


class CloudTriggerTests(AgentCase):
    def test_a_schedule_fires_once_when_due_and_moves_on(self):
        from datetime import timedelta

        from devtools import agents_triggers
        from devtools.models import AgentTrigger

        r = self.post('/api/agents/triggers/', {'agent_id': self.agent['id'], 'kind': 'schedule',
                                                'config': {'time': '09:00', 'prompt': 'Summarise'}})  # fmt: skip
        self.assertEqual(r.status_code, 200, r.content)
        t = AgentTrigger.objects.get(pk=r.json()['id'])
        AgentTrigger.objects.filter(pk=t.pk).update(
            next_fire_at=timezone.now() - timedelta(minutes=5)
        )
        self.assertEqual(agents_triggers.tick(), 1)
        self.assertEqual(agents_triggers.tick(), 0)  # moved to the next slot
        turn = AgentTurn.objects.get(trigger=t)
        self.assertEqual(
            (turn.prompt, turn.source, turn.origin), ('Summarise', 'trigger', 'Every day at 09:00')
        )
        self.assertIsNotNone(turn.work_id)  # it went to the box
        fires = self.client.get('/api/agents/triggers/fires/').json()
        self.assertEqual(fires[0]['trigger_id'], t.id)
        self.assertEqual(self.client.delete(f'/api/agents/triggers/{t.id}/').status_code, 204)
        chats = self.client.get(f'/api/agents/{self.agent["id"]}/sessions/').json()
        self.assertIsNone(chats[0]['trigger_id'])  # its chat offers no Edit trigger
        fires = self.client.get('/api/agents/triggers/fires/').json()
        self.assertEqual([(f['turn_id'], f['kind']) for f in fires], [(turn.id, None)])

    def test_one_broken_schedule_or_proactive_cron_does_not_stop_the_rest(self):
        from datetime import timedelta
        from unittest import mock

        from devtools import agents_triggers
        from devtools.models import Agent, AgentTrigger

        for prompt in ('Broken', 'Summarise'):
            self.post('/api/agents/triggers/', {'agent_id': self.agent['id'], 'kind': 'schedule',
                                                'config': {'time': '09:00', 'prompt': prompt}})  # fmt: skip
        AgentTrigger.objects.filter(kind='schedule').update(
            next_fire_at=timezone.now() - timedelta(minutes=5)
        )
        broken = AgentTrigger.objects.get(config__prompt='Broken')
        broken.config = {**broken.config, 'tz': 'Not/AZone'}
        broken.save(update_fields=['config'])
        Agent.objects.filter(pk=self.agent['id']).update(
            proactive='not a cron', proactive_at=timezone.now() - timedelta(days=1)
        )
        with mock.patch('devtools.agents_memory.tidy_due', return_value=0) as tidy:
            self.assertEqual(agents_triggers.tick(), 1)
        tidy.assert_called_once()
        self.assertEqual(AgentTurn.objects.get().prompt, 'Summarise')

    def test_a_deleted_project_s_agents_start_nothing(self):
        from datetime import timedelta

        from devtools import agents_triggers
        from devtools.models import AgentTrigger

        r = self.post('/api/agents/triggers/', {'agent_id': self.agent['id'], 'kind': 'webhook',
                                                'config': {'prompt': 'Go'}})  # fmt: skip
        hook = AgentTrigger.objects.get(pk=r.json()['id'])
        self.post('/api/agents/triggers/', {'agent_id': self.agent['id'], 'kind': 'schedule',
                                            'config': {'time': '09:00', 'prompt': 'Summarise'}})  # fmt: skip
        AgentTrigger.objects.filter(kind='schedule').update(
            next_fire_at=timezone.now() - timedelta(minutes=5)
        )
        type(self.project).objects.filter(pk=self.project.pk).update(deleted_at=timezone.now())
        self.assertEqual(agents_triggers.tick(), 0)
        with self.assertRaisesMessage(ValueError, 'was deleted'):
            agents_triggers.fire(hook)
        self.assertFalse(AgentTurn.objects.exists())

    def test_a_webhook_is_public_by_token_and_fills_its_prompt(self):
        r = self.post('/api/agents/triggers/', {'agent_id': self.agent['id'], 'kind': 'webhook',
                                                'config': {'prompt': 'Triage: {{issue.title}}'}})  # fmt: skip
        url = r.json()['url']
        self.assertNotIn('token_hash', r.json()['config'])
        path = url.split('://', 1)[1].split('/', 1)[1]
        self.client.logout()  # the caller is another app
        hit = self.post(f'/{path}', {'issue': {'title': 'Login broken'}})
        self.assertEqual(hit.status_code, 202, hit.content)
        self.assertEqual(
            AgentTurn.objects.get(pk=hit.json()['turn_id']).prompt, 'Triage: Login broken'
        )
        wrong = path.rstrip('/').rsplit('/', 1)[0] + '/nope/'
        self.assertEqual(self.post(f'/{wrong}', {}).status_code, 404)
        text = self.client.post(f'/{path}', data='not json', content_type='text/plain')
        self.assertEqual((text.status_code, AgentTurn.objects.count()), (400, 1))  # no turn started

    def test_a_trigger_can_choose_the_approvals_of_its_own_runs(self):
        from devtools import agents_box, agents_triggers
        from devtools.models import AgentTrigger, HostWork

        bad = {'agent_id': self.agent['id'], 'kind': 'webhook', 'config': {'approvals': 'yolo'}}
        self.assertEqual(self.post('/api/agents/triggers/', bad).status_code, 400)
        r = self.post(
            '/api/agents/triggers/', {**bad, 'config': {'prompt': 'Go', 'approvals': 'all'}}
        )
        turn = agents_triggers.fire(AgentTrigger.objects.get(pk=r.json()['id']))
        spec = agents_box.spec(HostWork.objects.get(pk=turn.work_id))
        self.assertEqual(spec['agent']['approvals'], 'all')  # the agent itself still asks
        self.assertEqual(
            self.client.get(f'/api/agents/{self.agent["id"]}/').json()['approvals'], 'ask'
        )
        follow = self.post(
            f'/api/agents/{self.agent["id"]}/turns/', {'prompt': 'and?', 'session': turn.session}
        )
        from devtools import agents
        from devtools.models import AgentEvent

        agents.settle(turn, AgentTurn.Status.FAILED, error='x')  # the follow-up runs now
        ran = AgentEvent.objects.get(pk=follow.json()['event_id']).turn
        self.assertNotIn('approvals', ran.settings)
        agents.settle(ran, AgentTurn.Status.DONE, final='ok')
        again = self.post(f'/api/agents/turns/{turn.id}/retry/', {})
        self.assertEqual(again.status_code, 200, again.content)  # Retry keeps the trigger's choice
        retried = AgentTurn.objects.order_by('-id').first()
        self.assertEqual(retried.settings['approvals'], 'all')

    def test_a_schedule_needs_a_prompt_and_an_agent_a_name_of_its_own(self):
        empty = {
            'agent_id': self.agent['id'],
            'kind': 'schedule',
            'config': {'time': '09:00', 'prompt': ' '},
        }
        self.assertEqual(self.post('/api/agents/triggers/', empty).status_code, 400)
        body = {
            'name': 'helper',
            'project_id': self.project.id,
            'provider': 'openrouter',
            'model': 'acme/m:free',
        }
        self.assertEqual(self.post('/api/agents/', body).status_code, 400)  # 'Helper' exists
        other = self.post('/api/agents/', {**body, 'name': 'Other'}).json()
        rename = self.client.patch(f'/api/agents/{other["id"]}/', {'name': 'HELPER'},
                                   content_type='application/json')  # fmt: skip
        self.assertEqual(rename.status_code, 400)

    def test_slack_triggers_need_a_channel_and_routes_in_the_workspace(self):
        r = self.post(
            '/api/agents/triggers/', {'agent_id': self.agent['id'], 'kind': 'mention', 'config': {}}
        )
        self.assertIn('channel', r.json()['detail'])
        stranger = self.elsewhere('X')
        routes = [{'name': 'Bugs', 'agent_id': stranger['id']}]
        r = self.post('/api/agents/triggers/', {'agent_id': self.agent['id'], 'kind': 'router',
                                                'config': {'channel_id': 'C1', 'routes': routes}})  # fmt: skip
        self.assertIn('same workspace', r.json()['detail'])


class WorkspaceKeyTests(AgentCase):
    def test_a_workspace_key_runs_agents_of_a_project_without_one(self):
        from unittest import mock

        from devtools import agents_login, execution
        from devtools.models import WorkspaceMembership

        bare = mkproject(name='Bare', owner=self.user, github_repo='o/b', execution_mode='cloud',
                         workspace=self.project.workspace)  # fmt: skip
        url = f'/api/agents/workspace-keys/?project_id={bare.id}'
        with mock.patch.object(agents_login.agent_models, 'fetch', return_value=[]):
            r = self.client.put(
                url, data={'provider': 'openai', 'key': 'sk-ws'}, content_type='application/json'
            )
        self.assertEqual(r.status_code, 200, r.content)
        self.assertNotIn('sk-ws', r.content.decode())  # never read back
        self.assertEqual(r.json()['keys'], [{'provider': 'openai', 'label': 'OpenAI'}])
        bare.refresh_from_db()
        self.assertEqual(
            agents_login.for_box(execution.of_project(bare), 'openai'),
            {'provider': 'openai', 'key': 'sk-ws'},
        )
        # Hosted has no just-me step: the workspace's key is the team's (pinned: the desktop
        # lane runs this file too, where the same key is just me).
        with mock.patch.object(agents_login.local_box, 'on_this_computer', return_value=False):
            labels = [
                p['label']
                for p in self.client.get(f'/api/agents/providers/?project_id={bare.id}').json()
            ]
        self.assertEqual(labels, [f'OpenAI · {bare.workspace.name} team'])
        # the project's own key wins over the workspace's
        self.assertEqual(
            agents_login.for_box(execution.of_project(self.project), 'openrouter')['key'],
            'sk-or-test',
        )
        # any member manages the workspace's keys (D3)
        member = User.objects.create_user('agents-m', 'm@t.com', 'pw')
        WorkspaceMembership.objects.create(workspace=self.project.workspace, user=member,
                                           role=WorkspaceMembership.Role.MEMBER,
                                           status=WorkspaceMembership.Status.ACTIVE)  # fmt: skip
        self.client.force_login(member)
        self.assertTrue(self.client.get(url).json()['can_edit'])
        self.assertEqual(
            self.client.delete(
                f'/api/agents/workspace-keys/openai/?project_id={bare.id}'
            ).status_code,
            200,
        )

    def test_a_refused_key_is_not_saved(self):
        from unittest import mock

        import httpx

        from devtools import agents_login

        refused = httpx.HTTPStatusError('no', request=httpx.Request('GET', 'https://x'),
                                        response=httpx.Response(401))  # fmt: skip
        with mock.patch.object(agents_login.agent_models, 'fetch', side_effect=refused):
            r = self.client.put(f'/api/agents/workspace-keys/?project_id={self.project.id}',
                                data={'provider': 'openai', 'key': 'bad'}, content_type='application/json')  # fmt: skip
        self.assertEqual(r.status_code, 400)
        self.assertIn('refused', r.json()['detail'])


class ProactiveTests(AgentCase):
    def test_a_due_agent_looks_read_only_and_nothing_leaves_no_chat(self):
        from devtools import agents_triggers

        self.patch({'proactive': '0 */4 * * *', 'proactive_tz': 'UTC'})
        from datetime import timedelta

        from devtools.models import Agent

        self.assertEqual(agents_triggers.proactive(), 0)  # just turned on: waits an interval
        Agent.objects.filter(pk=self.agent['id']).update(
            proactive_at=timezone.now() - timedelta(hours=5)
        )
        self.assertEqual(agents_triggers.proactive(), 1)
        self.assertEqual(agents_triggers.proactive(), 0)  # stamped: not again for 4 hours
        turn = AgentTurn.objects.get(origin='proactive')
        self.assertEqual(turn.settings['tools'], ['read', 'ls', 'find', 'grep'])
        self.finish(self.claim(), final='NOTHING')
        self.assertFalse(AgentTurn.objects.filter(pk=turn.pk).exists())

    def test_nothing_keeps_the_chat_when_a_message_waits_in_it(self):
        from devtools import agents_inbox

        agent = Agent.objects.get(pk=self.agent['id'])
        look = agents_inbox.post(agents_inbox.Source.PROACTIVE, agent=agent, text='look',
                                 origin='proactive').turn  # fmt: skip
        work_id = self.claim()
        waiting = self.turn('and this?', session=look.session)
        self.finish(work_id, final='NOTHING')
        self.assertEqual(AgentTurn.objects.get(pk=look.pk).status, 'done')
        self.assertEqual(HostWork.objects.get(pk=work_id).state, 'done')
        queued = AgentTurn.objects.get(events=waiting['event_id'])
        self.assertEqual(self.claim(), queued.work_id)

    def patch(self, body):
        url = f'/api/agents/{self.agent["id"]}/'
        r = self.client.patch(url, data=body, content_type='application/json')
        self.assertEqual(r.status_code, 200, r.content)
        return Agent.objects.get(pk=self.agent['id'])

    def test_changing_the_schedule_restarts_the_count_and_resaving_it_does_not(self):
        from datetime import timedelta

        on = {'proactive': '30 9 * * *', 'proactive_tz': 'Asia/Kolkata'}
        self.assertIsNotNone(self.patch(on).proactive_at)
        old = timezone.now() - timedelta(days=2)
        Agent.objects.filter(pk=self.agent['id']).update(proactive_at=old)
        self.assertEqual(self.patch({**on, 'name': 'Renamed'}).proactive_at, old)
        self.assertGreater(self.patch({'proactive_tz': 'UTC'}).proactive_at, old)
        Agent.objects.filter(pk=self.agent['id']).update(proactive_at=old)
        self.assertGreater(self.patch({'proactive': '0 * * * *'}).proactive_at, old)
        self.assertIsNone(self.patch({'proactive': ''}).proactive_at)

    def test_a_busy_agent_is_not_stamped_and_looks_once_it_is_idle(self):
        from datetime import timedelta

        from devtools import agents_triggers

        self.patch({'proactive': '0 * * * *'})
        stale = timezone.now() - timedelta(hours=3)
        Agent.objects.filter(pk=self.agent['id']).update(proactive_at=stale)
        self.turn()
        work_id = self.claim()
        self.client.get(f'/api/devtools/host/work/{work_id}/agent/', **_bearer(self.box))
        self.assertEqual(agents_triggers.proactive(), 0)
        self.assertEqual(Agent.objects.get(pk=self.agent['id']).proactive_at, stale)
        self.finish(work_id)
        self.assertEqual(agents_triggers.proactive(), 1)
        self.assertEqual(agents_triggers.proactive(), 0)
