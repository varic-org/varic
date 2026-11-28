"""Cloud agents: what an outside QA pass found — bad input, chats, approvals, deletes, and the
settings the box must honour.

DB-GATED: Django TestCases needing Postgres.

Run:
    infra/scripts/backend_tests.sh devtools.tests.test_cloud_agents_hardening
"""

from django.test import override_settings

from agents_core import rules as agent_rules
from devtools import host_work as hw
from devtools.factories import give_anthropic
from devtools.models import AgentTurn, HostWork

from .test_cloud_agents import AgentCase, _bearer


class HardeningTests(AgentCase):
    """What an outside QA pass found."""

    def trigger(self, kind, config):
        body = {'agent_id': self.agent['id'], 'kind': kind, 'config': config}
        return self.post('/api/agents/triggers/', body)

    def test_a_bad_schedule_or_match_is_a_400_never_a_500(self):
        for config in ({'every': 0}, {'every': []}, {'every': 5.5}, {'every': 10**12},
                       {'every': True}, {'every': 5, 'tz': 5}, {'every': 5, 'tz': 'Mars/Base'},
                       {'every': 5, 'tz': {}}, {'every': 5, 'tz': 0},
                       {'days': 5}, {'time': '25:00'}, {'cron': 5}, {'every': 5, 'prompt': 7}):  # fmt: skip
            self.assertEqual(self.trigger('schedule', config).status_code, 400, config)
        for words in (5, 'prod', [5], ['  ']):
            r = self.trigger('match', {'channel_id': 'C1', 'words': words})
            self.assertEqual(r.status_code, 400, words)

    def test_a_trigger_keeps_its_kind(self):
        t = self.trigger('schedule', {'every': 5, 'prompt': 'Check in'}).json()
        r = self.client.patch(f'/api/agents/triggers/{t["id"]}/', {'kind': 'webhook'},
                              content_type='application/json')  # fmt: skip
        self.assertEqual(r.status_code, 400)

    def test_a_trigger_moves_only_to_an_agent_of_its_workspace(self):
        t = self.trigger('schedule', {'every': 5, 'prompt': 'Check in'}).json()
        patch = lambda body: self.client.patch(f'/api/agents/triggers/{t["id"]}/', body,  # noqa: E731
                                               content_type='application/json')  # fmt: skip
        self.assertEqual(patch({'agent_id': 999999}).status_code, 404)
        for bad in ({'agent_id': 'x'}, {'agent_id': {}}, {'enabled': 'yes'}):
            self.assertEqual(patch(bad).status_code, 400, bad)
        other = self.post('/api/agents/', {'name': 'Other', 'project_id': self.project.id}).json()
        self.assertEqual(patch({'agent_id': other['id']}).json()['agent_name'], 'Other')
        self.assertEqual(patch({'agent_id': self.elsewhere('Far')['id']}).status_code, 400)

    def test_a_turn_continues_only_a_chat_that_exists(self):
        for session in (999, 0, -1, 10**12, 'x'):
            r = self.post(
                f'/api/agents/{self.agent["id"]}/turns/', {'prompt': 'hi', 'session': session}
            )
            self.assertIn(r.status_code, (400, 404), session)

    def test_sandbox_and_worktree_reach_the_box(self):
        r = self.client.patch(f'/api/agents/{self.agent["id"]}/', {'sandbox': False, 'worktree': True},
                              content_type='application/json')  # fmt: skip
        self.assertEqual((r.json()['sandbox'], r.json()['worktree']), (False, True))
        self.turn()
        spec = self.client.get(
            f'/api/devtools/host/work/{self.claim()}/agent/', **_bearer(self.box)
        ).json()
        self.assertEqual((spec['agent']['sandbox'], spec['agent']['worktree']), (False, True))

    def test_a_nul_in_a_prompt_is_dropped_not_a_server_error(self):
        started = self.turn('a\x00b')
        self.assertEqual(AgentTurn.objects.get(pk=started['turn_id']).prompt, 'ab')

    def test_deleting_an_agent_takes_its_queued_box_job_with_it(self):
        self.turn()
        r = self.client.delete(f'/api/agents/{self.agent["id"]}/')
        self.assertEqual((r.status_code, r.json()), (200, {'kept': []}))  # the desktop's shape
        self.assertFalse(HostWork.objects.filter(kind='agents', state='queued').exists())

    def test_an_approval_is_answered_once_and_an_unknown_one_is_404(self):
        self.turn()
        work_id = self.claim()
        self.client.get(f'/api/devtools/host/work/{work_id}/agent/', **_bearer(self.box))
        ask = {
            'event': 'step',
            'kind': 'approval',
            'name': 'bash',
            'payload': {'id': 'a1', 'text': 'x'},
        }
        self.beat(work_id, 1, [ask])
        self.assertEqual(
            self.post(
                '/api/agents/approvals/a1/', {'decision': 'allow', 'always': True}
            ).status_code,
            200,
        )
        self.assertEqual(
            self.post(
                '/api/agents/approvals/a1/', {'decision': 'allow', 'always': True}
            ).status_code,
            409,
        )
        self.assertEqual(len(self.beat(work_id, 2)['inbox']), 1)
        self.assertEqual(
            self.post('/api/agents/approvals/nope/', {'decision': 'deny'}).status_code, 404
        )

    def test_a_second_answer_after_the_box_took_the_first_is_409(self):
        from devtools.models import Agent

        self.turn()
        work_id = self.claim()
        self.client.get(f'/api/devtools/host/work/{work_id}/agent/', **_bearer(self.box))
        ask = {'event': 'step', 'kind': 'approval', 'name': 'bash',
               'payload': {'id': 'a1', 'text': 'x'}}  # fmt: skip
        self.beat(work_id, 1, [ask])
        url, body = '/api/agents/approvals/a1/', {'decision': 'allow', 'always': True}
        self.assertEqual(self.post(url, body).status_code, 200)
        self.assertEqual(len(self.beat(work_id, 2, ack=1)['inbox']), 0)  # the box took it
        self.assertEqual(self.post(url, body).status_code, 409)
        self.assertEqual(self.beat(work_id, 3, ack=1)['inbox'], [])
        self.assertEqual(len(Agent.objects.get(pk=self.agent['id']).rules), 1)

    def test_deleting_an_agent_with_waiting_turns_leaves_no_box_job(self):
        first = self.turn()
        self.turn('next', session=first['session'])
        self.turn('and then', session=first['session'])
        self.assertEqual(self.client.delete(f'/api/agents/{self.agent["id"]}/').status_code, 200)
        self.assertFalse(HostWork.objects.filter(kind='agents', state='queued').exists())

    def test_a_bad_agent_id_or_an_overlong_field_is_a_400(self):
        for agent_id in ({}, [self.agent['id']], 'x', True, None):
            body = {'agent_id': agent_id, 'kind': 'webhook', 'config': {}}
            r = self.post('/api/agents/triggers/', body)
            self.assertEqual((r.status_code, r.json()['detail']), (400, 'Choose an agent.'))
            r = self.post('/api/agents/triggers/router/try/', {'agent_id': agent_id})
            self.assertEqual(r.status_code, 400, agent_id)
        for field, size in (('name', 201), ('model', 201), ('provider', 61)):
            body = {'name': 'A', 'project_id': self.project.id, field: 'x' * size}
            self.assertEqual(self.post('/api/agents/', body).status_code, 400, field)
        r = self.client.patch(f'/api/agents/{self.agent["id"]}/', {'name': 'x' * 201},
                              content_type='application/json')  # fmt: skip
        self.assertEqual(r.status_code, 400)
        body = {'name': 5, 'project_id': self.project.id}
        self.assertEqual(self.post('/api/agents/', body).status_code, 400)
        for bad in ({'proactive': True}, {'rules': [{'pattern': 5, 'action': 'ask'}]}):
            r = self.client.patch(f'/api/agents/{self.agent["id"]}/', bad,
                                  content_type='application/json')  # fmt: skip
            self.assertEqual(r.status_code, 400, bad)

    def test_always_saves_a_rule_for_exactly_what_the_card_showed(self):
        self.turn()
        work_id = self.claim()
        self.client.get(f'/api/devtools/host/work/{work_id}/agent/', **_bearer(self.box))
        whole = 'export NPM_TOKEN=$T && npm publish ' + 'x' * 1200
        cards = {
            'a1': {'text': whole[:1000] + '… (234 more characters)', 'full': whole},
            'a2': {'text': 'shell'},  # a kind word is never the whole kind
            'a3': {'text': 'rm x', 'once': True},  # asks every time: no rule
            'a4': {'text': 'y', 'full': 'y' * (agent_rules.LONGEST + 1)},  # too long for a rule
        }
        self.beat(work_id, 1, [{'event': 'step', 'kind': 'approval', 'name': 'bash',
                                'payload': {'id': aid, **c}} for aid, c in cards.items()])  # fmt: skip
        saved = lambda: self.client.get(f'/api/agents/{self.agent["id"]}/').json()['rules']  # noqa: E731
        for aid, decision in (('a1', 'deny'), ('a2', 'allow'), ('a3', 'allow'), ('a4', 'allow')):
            r = self.post(f'/api/agents/approvals/{aid}/', {'decision': decision, 'always': True})
            self.assertEqual(r.status_code, 200, aid)
        self.assertEqual(saved(), [{'pattern': '[s]hell', 'action': 'allow'},
                                   {'pattern': whole, 'action': 'block'}])  # fmt: skip
        # a box cannot add rules of its own
        bad = [{'pattern': 'shell', 'action': 'allow'}]
        self.beat(work_id, 2, [{'event': 'rules', 'approval': 'a2', 'rules': bad}])
        self.assertEqual(len(saved()), 2)
        inbox = self.beat(work_id, 3)['inbox']
        self.assertEqual([i['approval'] for i in inbox], ['a1', 'a2', 'a3', 'a4'])

    def test_a_trigger_moves_to_another_agent_of_its_workspace(self):
        t = self.trigger('schedule', {'every': 5, 'prompt': 'Check in'}).json()

        def patch(body):
            url = f'/api/agents/triggers/{t["id"]}/'
            return self.client.patch(url, body, content_type='application/json')

        other = self.post('/api/agents/', {'name': 'B', 'project_id': self.project.id}).json()
        r = patch({'agent_id': other['id']})
        self.assertEqual((r.status_code, r.json()['agent_id']), (200, other['id']))
        self.assertEqual(patch({'agent_id': self.elsewhere('S')['id']}).status_code, 400)
        self.assertEqual(patch({'agent_id': 999999}).status_code, 404)
        self.assertEqual(patch({'agent_id': 'x'}).status_code, 400)
        rows = self.client.get('/api/agents/triggers/').json()
        self.assertEqual(rows[0]['agent_id'], other['id'])

    def test_only_a_webhook_has_a_url_token(self):
        r = self.trigger('schedule', {'every': 5, 'token_hash': 'abc'})
        self.assertEqual(r.json()['detail'], 'Only a webhook has a URL token.')
        t = self.trigger('schedule', {'every': 5, 'prompt': 'Check in'}).json()
        r = self.client.patch(f'/api/agents/triggers/{t["id"]}/',
                              {'config': {'every': 5, 'token_hash': 'abc'}},
                              content_type='application/json')  # fmt: skip
        self.assertEqual(r.status_code, 400)

    @override_settings(BOX_RPC_TRANSPORT='redis')  # hosted: the box's machine is not ours to see
    def test_health_does_not_claim_the_box_can_run_a_harness_or_a_sandbox(self):
        health = self.client.get('/api/agents/health/').json()
        self.assertFalse(any(h['installed'] for h in health['harnesses'].values()))
        self.assertEqual((health['sandbox']['ready'], health['sandbox']['image']), (None, None))

    def test_router_try_with_a_bad_config_is_a_400(self):
        routes = [{'name': 'bugs', 'agent_id': self.agent['id']}]
        bad_model = {'routes': routes, 'model': 5}
        for config in ('x', ['a'], {'routes': 5}, {'routes': ['x']}, bad_model):
            body = {'agent_id': self.agent['id'], 'config': config, 'message': 'hi'}
            r = self.post('/api/agents/triggers/router/try/', body)
            self.assertEqual(r.status_code, 400, config)

    def test_a_long_channel_name_is_a_400_and_a_long_origin_fits_its_column(self):
        from devtools import agents_triggers
        from devtools.models import AgentTrigger

        r = self.trigger('mention', {'channel_id': 'C1', 'channel_name': 'x' * 81})
        self.assertEqual(r.status_code, 400)
        cron = '0 ' + ','.join(['0'] * 200) + ' * * *'
        t = AgentTrigger.objects.get(
            pk=self.trigger('schedule', {'cron': cron, 'prompt': 'Check in'}).json()['id']
        )
        self.assertEqual(len(agents_triggers.fire(t).origin), 200)

    def test_a_trigger_saved_with_an_old_long_channel_name_can_still_be_paused(self):
        from devtools.models import AgentTrigger

        good = {'channel_id': 'C1', 'channel_name': 'eng'}
        t = AgentTrigger.objects.get(pk=self.trigger('mention', good).json()['id'])
        old = {'channel_id': 'C1', 'channel_name': 'x' * 81}
        AgentTrigger.objects.filter(pk=t.pk).update(config=old)
        url = f'/api/agents/triggers/{t.pk}/'
        r = self.client.patch(url, {'enabled': False}, content_type='application/json')
        self.assertEqual((r.status_code, r.json()['enabled']), (200, False))
        r = self.client.patch(url, {'config': old}, content_type='application/json')
        self.assertEqual(r.status_code, 400)

    def test_a_router_whose_route_agent_is_gone_can_still_be_paused(self):
        other = self.post('/api/agents/', {'name': 'B', 'project_id': self.project.id}).json()
        config = {'channel_id': 'C1', 'routes': [{'name': 'Bugs', 'agent_id': other['id']}]}
        t = self.trigger('router', config).json()
        self.assertEqual(self.client.delete(f'/api/agents/{other["id"]}/').status_code, 200)
        url = f'/api/agents/triggers/{t["id"]}/'
        r = self.client.patch(url, {'enabled': False}, content_type='application/json')
        self.assertEqual((r.status_code, r.json()['enabled']), (200, False))
        r = self.client.patch(url, {'config': config}, content_type='application/json')
        self.assertIn('same workspace', r.json()['detail'])

    def test_agent_turns_have_their_own_slots_beside_the_box_s_other_work(self):
        """One turn waiting on a person must not hold up setup or the box's other agents."""
        self.turn()
        self.claim()
        give_anthropic(self.project)
        hw.enqueue(self.project)
        setup = self.client.get('/api/devtools/host/next-work/?kinds=setup', **_bearer(self.box))
        self.assertEqual(setup.status_code, 200)  # beside the turn, at max_concurrent=1
        for _ in range(hw.AGENT_SLOTS - 1):
            self.assertFalse(self.turn()['queued'])
            self.claim()
        self.assertTrue(self.turn()['queued'], 'it waits for a free slot on the box')
        full = self.client.get('/api/devtools/host/next-work/?kinds=agents', **_bearer(self.box))
        self.assertEqual(full.status_code, 204)

    def test_a_pi_turn_needs_a_model(self):
        self.client.patch(
            f'/api/agents/{self.agent["id"]}/', {'model': ''}, content_type='application/json'
        )
        r = self.post(f'/api/agents/{self.agent["id"]}/turns/', {'prompt': 'hi'})
        self.assertEqual(r.status_code, 400)
        self.assertIn('Pi needs a model', r.json()['detail'])


class ScheduleContinuityTests(AgentCase):
    def schedule(self, **more):
        from devtools.models import AgentTrigger

        r = self.post('/api/agents/triggers/', {'agent_id': self.agent['id'], 'kind': 'schedule',
                                                'config': {'every': 60, 'prompt': 'Summarise', **more}})  # fmt: skip
        self.assertEqual(r.status_code, 200, r.content)
        return AgentTrigger.objects.get(pk=r.json()['id'])

    def test_a_schedule_set_to_continue_goes_on_in_one_chat(self):
        from devtools import agents_triggers
        from devtools.models import AgentEvent

        t = self.schedule(**{'continue': True})
        first = agents_triggers.fire(t)
        self.assertIsNone(agents_triggers.fire(t))  # it waits for the first run
        self.assertEqual(AgentEvent.objects.get(status='pending').session, first.session)
        self.assertEqual(
            self.client.delete(
                f'/api/agents/{self.agent["id"]}/sessions/{first.session}/'
            ).status_code,
            409,  # its turns are still queued: a running chat is not deleted
        )

    def test_test_runs_a_trigger_that_is_off_and_says_why_when_nothing_runs(self):
        from unittest import mock

        from devtools import this_computer
        from devtools.models import AgentTrigger

        t = self.schedule()
        AgentTrigger.objects.filter(pk=t.pk).update(enabled=False)
        r = self.post(f'/api/agents/triggers/{t.pk}/test/', {})
        self.assertEqual(r.status_code, 200, r.content)
        self.assertIsNotNone(r.json()['turn_id'])
        with mock.patch.object(this_computer, 'may_run', return_value=False):
            r = self.post(f'/api/agents/triggers/{t.pk}/test/', {})
        self.assertEqual(r.status_code, 400, r.content)
        self.assertIn('does not run here', r.json()['detail'])

    def test_without_it_each_run_is_a_new_chat_and_a_bad_value_is_refused(self):
        from devtools import agents_triggers

        t = self.schedule()
        self.assertNotEqual(agents_triggers.fire(t).session, agents_triggers.fire(t).session)
        r = self.post('/api/agents/triggers/', {'agent_id': self.agent['id'], 'kind': 'schedule',
                                                'config': {'every': 60, 'continue': 'yes'}})  # fmt: skip
        self.assertEqual(r.status_code, 400)
