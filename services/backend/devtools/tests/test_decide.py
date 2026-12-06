"""The decision model (devtools/decide.py): which one a project uses, the two Decisions APIs it
speaks, the router on it, and auto-approval through the box.

DB-GATED: Django TestCases needing Postgres.

Run:
    infra/scripts/backend_tests.sh devtools.tests.test_decide
"""

import os

import django

os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'config.settings')
django.setup()

from unittest import mock  # noqa: E402

from devtools import agents_router, decide  # noqa: E402
from devtools.models import ProjectCredential  # noqa: E402
from devtools.tests.test_cloud_agents import AgentCase, _bearer  # noqa: E402


class Answer:
    def __init__(self, data, status=200):
        self.data, self.status_code = data, status

    def json(self):
        return self.data


class DecideTests(AgentCase):
    def keys(self, **keys):
        cred, _ = ProjectCredential.objects.get_or_create(project=self.project)
        cred.extra_provider_keys = keys
        cred.save()
        self.project = type(self.project).objects.get(pk=self.project.pk)  # not its cached keys

    def test_automatic_keeps_its_provider_when_openrouter_is_added_and_a_choice_is_kept(self):
        self.keys(openai='sk-o')
        self.assertEqual(decide.which(self.project)[0], 'gpt-6-luna')
        self.keys(openai='sk-o', openrouter='sk-r')
        self.assertEqual(decide.which(self.project)[:2], ('gpt-6-luna', 'sk-o'))
        self.keys(openrouter='sk-r')  # the only key: Automatic uses it
        self.assertEqual(decide.which(self.project)[:2], ('jev', 'sk-r'))
        self.keys(openai='sk-o', openrouter='sk-r')
        self.project.decision_model = 'jev'
        self.assertEqual(decide.which(self.project)[:2], ('jev', 'sk-r'))
        self.project.decision_model = 'llm:openrouter/openai/gpt-5.4-nano'
        self.assertEqual(
            decide.which(self.project), ('llm', 'sk-r', 'openrouter/openai/gpt-5.4-nano')
        )
        self.keys()
        self.assertEqual(decide.which(self.project)[0], '')
        with self.assertRaises(ValueError):
            decide.check('gpt-4o')

    def test_a_model_that_times_out_is_a_value_error_every_caller_handles(self):
        import requests

        self.keys(openrouter='sk-r')
        with mock.patch('requests.post', side_effect=requests.Timeout('read timed out')):
            with self.assertRaisesRegex(ValueError, 'did not answer'):
                decide.choice(self.project, 'q', {'a': 'A'}, 'x')

    def wire(self, text):
        """`base._post` answering `text` on the chat wire; what it was sent lands in `.sent`."""
        reply = {'choices': [{'message': {'content': text}, 'finish_reason': 'stop'}], 'usage': {}}
        sent = []

        def post(url, headers, payload, *_rest):
            sent.append((url, headers['Authorization'], payload['model']))
            return Answer(reply)

        patcher = mock.patch('llm_core.providers.base._post', side_effect=post)
        patcher.start()
        self.addCleanup(patcher.stop)
        return sent

    def test_a_chat_model_on_openrouter_is_asked_at_openrouter_under_its_whole_name(self):
        # `anthropic/` heads OpenRouter's own id: it is not a prefix of ours to take off.
        self.keys(openrouter='sk-r', anthropic='sk-ant-other')
        sent = self.wire('{"choice": "a", "confidence": 0.9, "yes": 0.8}')
        for chosen, wire in (('openrouter/anthropic/claude-haiku-4.5', 'anthropic/claude-haiku-4.5'),
                             ('openrouter/meta-llama/y:free', 'meta-llama/y:free')):  # fmt: skip
            self.project.decision_model = f'llm:{chosen}'
            self.assertEqual(decide.choice(self.project, 'q', {'a': 'A'}, 'x'), ('a', 0.9))
            self.assertEqual(decide.predicate(self.project, 'q?', {'f': 'v'}), 0.8)
            self.assertEqual(
                sent, [('https://openrouter.ai/api/v1/chat/completions', 'Bearer sk-r', wire)] * 2
            )
            sent.clear()

    def test_a_router_on_an_openrouter_agent_asks_openrouter_for_the_agents_own_id(self):
        from devtools.models import Agent

        routes = [{'agent_id': self.agent['id'], 'name': 'Helper', 'description': 'everything'}]
        self.keys(openrouter='sk-r')
        sent = self.wire('1')
        agent = Agent.objects.get(pk=self.agent['id'])
        agent.provider = 'openrouter'
        for model in ('anthropic/claude-haiku-4.5', 'meta-llama/y:free'):
            got = agents_router.classify(agent, {'routes': routes, 'model': model}, 'hi')
            self.assertEqual((got['via'], got['model']), ('router-model', model))
            self.assertEqual(
                sent, [('https://openrouter.ai/api/v1/chat/completions', 'Bearer sk-r', model)]
            )
            sent.clear()

    def test_a_second_opinion_comes_from_another_model_or_none(self):
        self.keys(openai='sk-o', openrouter='sk-r')
        self.assertEqual(decide._second(self.project)[:2], ('jev', 'sk-r'))
        self.project.decision_model = 'jev'
        self.assertEqual(decide._second(self.project)[:2], ('gpt-6-luna', 'sk-o'))
        self.keys(openai='sk-o')
        self.assertEqual(decide.choice(self.project, 'q', {'a': 'A'}, 'x', second=True), (None, 0))

    def test_jev_and_luna_are_asked_in_their_own_shapes(self):
        sent = []

        def post(url, json, **kw):
            sent.append((url, json))
            if 'openrouter' in url:
                return Answer({'answers': {'pick': {'choice': '2. Oncall', 'confidence': 0.91},
                                           'yes': {'noul': 0.97}}})  # fmt: skip
            return Answer({'answers': [{'type': 'predicate', 'probability': 0.12}]})

        self.keys(openrouter='sk-r', openai='sk-o')
        self.project.decision_model = 'jev'
        with mock.patch('requests.post', side_effect=post):
            got = decide.choice(
                self.project, 'Who?', {'1. Releases': 'r', '2. Oncall': 'o'}, 'site is down'
            )
            self.assertEqual(got, ('2. Oncall', 0.91))
            self.assertEqual(decide.predicate(self.project, 'Routine?', {'tool': 'bash'}), 0.97)
            self.project.decision_model = 'gpt-6-luna'
            self.assertEqual(decide.predicate(self.project, 'Routine?', {'tool': 'bash'}), 0.12)
        jev = sent[0][1]
        self.assertEqual(jev['model'], 'typesafe/jev-1.13')
        self.assertIn(
            'none', jev['questions']['pick']['criteria']
        )  # "none fits" is always on offer
        self.assertEqual(sent[2][1]['questions'][0]['type'], 'predicate')

    def test_the_router_routes_on_the_decision_model_and_says_when_it_cannot(self):
        routes = [{'agent_id': self.agent['id'], 'name': 'Helper', 'description': 'everything'}]
        self.keys(openrouter='sk-r')
        answer = {'answers': {'pick': {'choice': '1. Helper', 'confidence': 0.55}}}
        with mock.patch('requests.post', return_value=Answer(answer)):
            from devtools.models import Agent

            agent = Agent.objects.get(pk=self.agent['id'])
            low = agents_router.classify(agent, {'routes': routes}, 'hi')
            answer['answers']['pick']['confidence'] = 0.9
            high = agents_router.classify(agent, {'routes': routes}, 'help me')
        self.assertEqual(
            (low['agent_id'], high['agent_id']), (None, self.agent['id'])
        )  # below FLOOR asks

    def agent_row(self):
        from devtools.models import Agent

        agent = Agent.objects.get(pk=self.agent['id'])
        agent.provider = 'openai'
        return agent

    def test_a_routed_message_says_which_path_answered(self):
        from devtools.models import Agent

        routes = [{'agent_id': self.agent['id'], 'name': 'Helper', 'description': 'everything'}]
        jev = {'answers': {'pick': {'choice': '1. Helper', 'confidence': 0.9}}}
        luna = {'answers': [{'choice': '1. Helper', 'confidence': 0.9}]}
        chat = mock.Mock(text='{"choice": "1. Helper", "confidence": 0.9}')

        def via(keys, patch, reply, chosen='', **config):
            self.keys(**keys)
            Project = type(self.project)
            Project.objects.filter(pk=self.project.pk).update(decision_model=chosen)
            agent = Agent.objects.get(pk=self.agent['id'])  # fresh: its project reads the new keys
            agent.provider = 'openai'
            with mock.patch(patch, return_value=reply):
                return agents_router.classify(agent, {'routes': routes, **config}, 'hi')['via']

        post = 'requests.post'
        complete = 'llm_core.providers.vendor_complete.complete'
        self.assertEqual(
            [
                via({'openrouter': 'sk-r'}, post, Answer(jev)),
                via({'openai': 'sk-o'}, post, Answer(luna)),
                via({'openai': 'sk-o'}, complete, chat, 'llm:openai/gpt-5.4-nano'),
                via({'openai': 'sk-o'}, complete, chat, model='gpt-5.4-nano'),
                via({'openai': 'sk-o'}, complete, chat, 'llm:openrouter/x'),
            ],
            ['openrouter-decisions', 'openai-decisions', 'chat-model', 'router-model', 'fallback'],
        )

    def test_a_routed_message_asks_which_decision_model_once(self):
        self.keys(openrouter='sk-r')
        routes = [{'agent_id': self.agent['id'], 'name': 'Helper', 'description': 'everything'}]
        with (
            mock.patch.object(decide, 'choice', return_value=('1. Helper', 0.9)),
            mock.patch.object(decide, 'which', wraps=decide.which) as which,
        ):
            got = agents_router.classify(self.agent_row(), {'routes': routes}, 'hi')
        self.assertEqual((which.call_count, got['via']), (1, 'openrouter-decisions'))

    def test_the_project_serves_the_decision_options_check_accepts(self):
        got = self.client.get(f'/api/devtools/projects/{self.project.id}/').json()[
            'decision_options'
        ]
        self.assertEqual(
            [(o['id'], o['provider']) for o in got],
            [('gpt-6-luna', 'openai'), ('jev', 'openrouter')],
        )
        for o in got:
            self.assertEqual(decide.check(o['id']), o['id'])
            self.assertTrue(o['label'] and o['model'])

    def test_the_box_asks_varic_for_auto_approval(self):
        self.turn()
        work = self.claim()
        url = f'/api/devtools/host/work/{work}/agent/decide/'
        self.keys()
        none = self.post(url, {'tool': 'bash', 'text': 'npm test'}, **_bearer(self.box)).json()
        self.assertIn('No decision model', none['error'])
        self.keys(openrouter='sk-r')
        with mock.patch(
            'requests.post', return_value=Answer({'answers': {'yes': {'noul': 0.88}}})
        ) as p:
            got = self.post(url, {'tool': 'bash', 'text': 'npm test'}, **_bearer(self.box)).json()
        self.assertEqual(got, {'probability': 0.88})
        self.assertEqual(p.call_args.kwargs['json']['state']['input'], 'npm test')

    def test_the_setting_is_saved_and_checked(self):
        url = f'/api/devtools/projects/{self.project.id}/'
        r = self.client.patch(url, {'decision_model': 'jev'}, content_type='application/json')
        self.assertEqual((r.status_code, r.json()['decision_model']), (200, 'jev'))
        bad = self.client.patch(url, {'decision_model': 'gpt-4o'}, content_type='application/json')
        self.assertEqual(bad.status_code, 400)
        agent = self.client.patch(f'/api/agents/{self.agent["id"]}/', {'approvals': 'sometimes'},
                                  content_type='application/json')  # fmt: skip
        self.assertEqual(agent.status_code, 400)
