"""Run with: a person starts a webhook trigger's run by hand, its prompt filled from typed fields.

Run: SQLITE_LANE_ALL=1 bash infra/scripts/backend_tests_sqlite.sh devtools.tests.test_agents_run_with
"""

from django.test import tag

from agents_core import triggers as shared
from devtools.models import AgentTurn
from devtools.tests.test_cloud_agents import AgentCase


@tag('desktop')
class RunWithTests(AgentCase):
    def make(self, kind='webhook', **config):
        r = self.post('/api/agents/triggers/', {'agent_id': self.agent['id'], 'kind': kind,
                                                'config': config, 'enabled': False})  # fmt: skip
        self.assertEqual(r.status_code, 200, r.content)
        return r.json()

    def run_with(self, trigger, inputs):
        return self.post(f'/api/agents/triggers/{trigger["id"]}/run/', {'inputs': inputs})

    def test_a_webhook_lists_the_fields_its_prompt_takes(self):
        t = self.make(prompt='Fix {{pull_request.html_url}} for {{ who }}. {{body}} {{who}}')
        self.assertEqual(t['fields'], ['pull_request.html_url', 'who'])
        github = self.make(github={'event': 'issues', 'repo': 'acme/web'})
        self.assertEqual(
            github['fields'],
            ['issue.number', 'issue.title', 'repository.full_name', 'issue.html_url'],
        )
        self.assertEqual(self.make(prompt='Do your job.')['fields'], [])
        self.assertNotIn('fields', self.make('schedule', prompt='p', time='09:00'))

    def test_the_typed_fields_fill_the_prompt_of_a_paused_trigger_past_its_filter(self):
        t = self.make(prompt='Fix the comments on {{pull_request.html_url}} ({{note}}).',
                      only={'action': ['submitted']})  # fmt: skip
        r = self.run_with(t, {'pull_request.html_url': ' https://github.com/acme/web/pull/7 ', 'note': ''})  # fmt: skip
        self.assertEqual(r.status_code, 200, r.content)
        turn = AgentTurn.objects.get(pk=r.json()['turn_id'])
        self.assertEqual(turn.prompt, 'Fix the comments on https://github.com/acme/web/pull/7 ().')
        self.assertEqual(turn.origin, 'Run with https://github.com/acme/web/pull/7')
        self.assertEqual(turn.trigger_id, t['id'])

    def test_a_field_it_does_not_take_nothing_typed_or_no_fields_is_refused(self):
        t = self.make(prompt='Review {{number}}')
        for inputs in ({'other': 'x'}, {'number': 7}, {'number': '  '}, {}, None, ['7']):
            with self.subTest(inputs=inputs):
                self.assertEqual(self.run_with(t, inputs).status_code, 400)
        self.assertEqual(self.run_with(self.make(prompt='Do it.'), {}).status_code, 400)
        schedule = self.make('schedule', prompt='{{number}}', time='09:00')
        self.assertEqual(self.run_with(schedule, {'number': '7'}).status_code, 400)
        self.assertFalse(AgentTurn.objects.exists())

    def test_text_too_long_is_said_without_naming_a_field(self):
        t = self.make(prompt='Review {{pull_request.html_url}}')
        r = self.run_with(t, {'pull_request.html_url': 'x' * 2001})
        self.assertEqual(r.status_code, 400)
        self.assertEqual(r.json()['detail'], 'Each box takes text, up to 2,000 characters.')

    def test_an_agent_with_no_model_is_refused_in_the_form_and_fails_in_the_open_elsewhere(self):
        from agents_core.login import NO_MODEL
        from devtools.models import Agent

        t = self.make(prompt='Review {{number}}')
        Agent.objects.filter(pk=self.agent['id']).update(model='')
        r = self.run_with(t, {'number': '7'})
        self.assertEqual((r.status_code, r.json()['detail']), (400, NO_MODEL))
        self.assertFalse(AgentTurn.objects.exists())
        # Nobody is there to read a refusal of a webhook's or a schedule's run: a failed run says it.
        hooked = self.make(prompt='Review {{number}}')
        r = self.client.patch(f'/api/agents/triggers/{hooked["id"]}/', data={'enabled': True},
                              content_type='application/json')  # fmt: skip
        self.assertEqual(r.status_code, 200, r.content)
        path = hooked['url'].split('://', 1)[1].split('/', 1)[1]
        self.client.logout()
        hit = self.post(f'/{path}', {'number': 7})
        turn = AgentTurn.objects.get(pk=hit.json()['turn_id'])
        self.assertEqual((turn.status, turn.error), ('failed', NO_MODEL))
        # A person's own message is refused where they typed it.
        self.client.force_login(self.user)
        r = self.post(f'/api/agents/{self.agent["id"]}/turns/', {'prompt': 'hi'})
        self.assertIn(NO_MODEL, r.json()['detail'])

    def test_dotted_fields_nest_and_a_clash_is_said(self):
        self.assertEqual(
            shared.filled({'issue.title': 'Bug', 'issue.number': '7', 'action': 'opened'}),
            {'issue': {'title': 'Bug', 'number': '7'}, 'action': 'opened'},
        )
        for clash in ({'a': 'x', 'a.b': 'y'}, {'a.b': 'y', 'a': 'x'}):
            with self.subTest(clash=clash), self.assertRaises(ValueError):
                shared.filled(clash)
