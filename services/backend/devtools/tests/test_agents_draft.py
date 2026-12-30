"""Create via AI (R869). Run: infra/scripts/backend_tests.sh devtools.tests.test_agents_draft"""

import json
import os
from unittest import mock

import django

os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'config.settings')
django.setup()

from django.contrib.auth.models import User
from django.test import tag

from devtools import agents_sources, utility_llm
from devtools.factories import mkproject, vendor_model
from devtools.tests.test_cloud_agents import AgentCase
from llm_core.providers.base import CompletionResult
from llm_core.runtime.scrub import NO_AI

URL = '/api/agents/draft/turn/'
REAL_ROWS = agents_sources.rows
SOURCES = [
    {'id': '7', 'name': 'Sentry', 'database': False, 'host': 'sentry.io', 'mark': 'sentry',
     'problem': '', 'no_access': False},
    {'id': '8', 'name': 'Billing DB', 'database': True, 'host': 'db', 'mark': 'postgres',
     'problem': '', 'no_access': False},
    {'id': '9', 'name': 'Old Jira', 'database': False, 'host': 'j', 'mark': 'jira',
     'problem': 'turned off in Integrations', 'no_access': False},
]  # fmt: skip


def _questions(multi):
    q = {'id': 'q1', 'text': 'Which sources?', 'multi': multi, 'options': [
        {'id': 'a', 'label': 'Sentry', 'recommended': True, 'evidence': 'you named it'},
        {'id': 'b', 'label': 'Billing DB'}]}  # fmt: skip
    return (
        f'Two sources are connected.\n\n```varic-questions\n{json.dumps({"questions": [q]})}\n```'
    )


def _draft(draft, needs=()):
    body = json.dumps({'draft': draft, 'needs': list(needs)})
    return f'Here is the setup.\n\n```varic-agent-draft\n{body}\n```'


class DraftCase(AgentCase):
    def setUp(self):
        super().setUp()
        self.project.model = vendor_model('openai')
        self.project.save(update_fields=['model'])
        cred = self.project.credential
        cred.extra_provider_keys = {**cred.extra_provider_keys, 'openai': 'sk-project-openai'}
        cred.save()
        self.slack = False
        self.patches = [
            mock.patch('devtools.agents_github.token', lambda ctx: 'ghp_x'),
            mock.patch('devtools.agents_github.repo', lambda p: 'o/r'),
            mock.patch('devtools.agents_github.listed', lambda ctx: {'connected': True, 'repos': [
                {'full_name': 'o/r', 'private': True}, {'full_name': 'o/web', 'private': False}]}),
            mock.patch('devtools.agents_slack.connection', lambda p, w: object() if self.slack else None),
            mock.patch('devtools.agents_sources.rows', lambda p, w, actor: SOURCES),
            mock.patch('devtools.agents_sources.validate', lambda agent, value, saver: value),
        ]  # fmt: skip
        for p in self.patches:
            p.start()
        self.addCleanup(mock.patch.stopall)

    def ask(self, reply, body=None, **kw):
        """One turn on a faked vendor: (response, the system prompt and model it was sent)."""
        seen = {}

        def complete(provider, model, key, prompt, system='', **_):
            seen.update(model=model, system=system, prompt=prompt)
            return CompletionResult(reply, model)

        payload = {'project_id': self.project.id, 'agent_id': self.agent['id'],
                   'messages': [{'role': 'user', 'text': 'Review PRs in my repos'}],
                   'form': {'name': 'Helper', 'model': 'acme/m:free'}, **(body or {})}  # fmt: skip
        with mock.patch('llm_core.providers.vendor_complete.complete', side_effect=complete):
            r = self.post(URL, payload, **kw)
        return r, seen


@tag('desktop')
class DraftTurnTests(DraftCase):
    def test_a_question_turn_parses_single_and_multi_and_hides_the_fence(self):
        for multi in (False, True):
            with self.subTest(multi=multi):
                r, _ = self.ask(_questions(multi))
                self.assertEqual(r.status_code, 200, r.content)
                out = r.json()
                self.assertEqual(out['text'], 'Two sources are connected.')
                self.assertIn('```varic-questions', out['raw'])
                self.assertIs(out['questions'][0]['multi'], multi)
                self.assertEqual([o['id'] for o in out['questions'][0]['options']], ['a', 'b'])
                self.assertEqual((out['draft'], out['problems']), (None, []))

    def test_a_multi_answer_reaches_the_model_as_every_label_chosen(self):
        answers = '```varic-answers\n{"answers": [{"id": "q1", "option": ["a", "b"]}]}\n```'
        msgs = [{'role': 'user', 'text': 'Review PRs'},
                {'role': 'assistant', 'text': _questions(True)},
                {'role': 'user', 'text': answers}]  # fmt: skip
        _, seen = self.ask(_draft({'name': 'Reviewer'}), {'messages': msgs})
        self.assertIn('Sentry  [option a]; Billing DB  [option b]', seen['prompt'])

    def test_a_draft_turn_keeps_valid_values(self):
        draft = {'name': 'PR reviewer', 'summary': 'Reviews PRs', 'instructions': 'Review.',
                 'tools': ['read', 'grep'], 'repos': ['o/web'], 'approvals': 'ask',
                 'effort': 'medium', 'network': True, 'model': '',
                 'sources': {'ids': ['7', '8'], 'change': ['7', '8']},
                 'rules': [{'pattern': 'git push*', 'action': 'ask'}],
                 'triggers': [{'kind': 'webhook', 'config': {'github': {'event': 'pull_request',
                                                                       'repo': 'o/web'}}}]}  # fmt: skip
        r, _ = self.ask(_draft(draft))
        out = r.json()
        self.assertEqual(out['problems'], [])
        got = out['draft']
        self.assertEqual(got['tools'], ['read', 'grep', 'ls', 'find'])
        self.assertEqual(got['repos'], ['o/web'])
        self.assertEqual(got['sources'], {'ids': ['7', '8'], 'change': ['7']})  # a db reads only
        self.assertEqual(got['triggers'][0]['kind'], 'webhook')
        self.assertEqual(out['needs'], [])
        self.assertEqual(out['text'], 'Here is the setup.')

    def test_what_a_save_would_refuse_is_dropped_with_a_sentence(self):
        draft = {'name': 'Helper2', 'tools': ['read', 'teleport'], 'repos': ['evil/repo'],
                 'sources': {'ids': ['9', '404'], 'change': []}, 'approvals': 'never',
                 'model': 'gpt-made-up', 'triggers': [{'kind': 'router', 'config': {}},
                 {'kind': 'schedule', 'config': {'prompt': '', 'time': '09:00'}}]}  # fmt: skip
        r, _ = self.ask(_draft(draft))
        out = r.json()
        self.assertEqual(out['draft']['tools'], ['read', 'ls', 'find'])
        self.assertEqual(out['draft']['repos'], [])
        self.assertEqual(out['draft']['sources'], {'ids': [], 'change': []})
        self.assertEqual(out['draft']['triggers'], [])
        self.assertNotIn('approvals', out['draft'])
        self.assertNotIn('model', out['draft'])
        said = ' '.join(out['problems'])
        for word in (
            'teleport',
            'evil/repo',
            '404',
            'Old Jira',
            'never',
            'Model',
            'router',
            'schedule',
        ):
            self.assertIn(word, said)

    def test_a_taken_name_is_dropped_but_its_own_name_is_kept(self):
        self.post('/api/agents/', {'name': 'Taken', 'project_id': self.project.id})
        r, _ = self.ask(_draft({'name': 'taken'}))
        self.assertNotIn('name', r.json()['draft'])
        r, _ = self.ask(_draft({'name': 'Helper'}))
        self.assertEqual(r.json()['draft']['name'], 'Helper')

    def test_bad_model_output_is_a_problem_never_a_500(self):
        r, _ = self.ask('Here.\n\n```varic-agent-draft\n{"draft": \n```')
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.json()['draft'], None)
        self.assertIn('setup came back broken', r.json()['problems'][0])
        self.assertNotIn('bad_json', r.json()['problems'][0])

    def test_a_draft_never_switches_read_files_off(self):
        r, _ = self.ask(_draft({'tools': ['write', 'edit']}))
        self.assertEqual(r.json()['draft']['tools'], ['write', 'edit', 'read', 'ls', 'find'])
        r, _ = self.ask(_draft({'name': 'Helper'}))
        self.assertNotIn('tools', r.json()['draft'])

    def test_a_bare_or_json_fenced_block_is_read_like_a_fenced_one(self):
        body = json.dumps({'draft': {'name': 'Reviewer', 'summary': 'Reviews {things}'}})
        for raw in (f'Here it is.\n{body}', f'Here it is.\n```json\n{body}\n```', body,
                    f'Here it is.\n{body}}}', f'Here it is.\n{{{body}\n}}\n}}'):  # fmt: skip
            with self.subTest(raw=raw):
                out = self.ask(raw)[0].json()
                self.assertEqual(out['draft']['name'], 'Reviewer')
                self.assertEqual(out['problems'], [])
                self.assertEqual(out['text'], '' if raw == body else 'Here it is.')
        q = json.loads(_questions(True).split('```varic-questions\n')[1].split('\n```')[0])
        out = self.ask(f'Pick one: {{like this}}\n{json.dumps(q)}')[0].json()
        self.assertEqual(out['questions'][0]['text'], 'Which sources?')
        self.assertEqual(out['text'], 'Pick one: {like this}')

    def test_unreadable_json_is_a_problem_and_never_shown(self):
        for raw in (
            '{"draft": {"name": "x",',
            'Sure.\n```varic-agent-draft\n{"draft": {',
            '{"questions": 5}',
        ):
            with self.subTest(raw=raw):
                out = self.ask(raw)[0].json()
                self.assertEqual((out['draft'], out['questions'], out['text']), (None, None, ''))
                self.assertEqual(len(out['problems']), 1)
        out = self.ask('Just prose, no block.')[0].json()
        self.assertEqual((out['text'], out['problems']), ('Just prose, no block.', []))

    def test_connections_are_in_the_prompt_and_missing_ones_are_needs(self):
        draft = {'triggers': [{'kind': 'mention', 'config': {'prompt': 'help'}}]}
        r, seen = self.ask(
            _draft(
                draft,
                [
                    {'kind': 'github', 'label': 'GitHub', 'why': 'x'},
                    {'kind': 'tracker', 'label': 'Jira', 'why': 'tickets'},
                ],
            )
        )
        system = seen['system']
        self.assertIn('GitHub: connected', system)
        self.assertIn('Slack: NOT connected', system)
        self.assertIn("'o/web'", system)
        self.assertIn("id '7' name 'Sentry'", system)
        self.assertIn("'Old Jira': 'turned off in Integrations'", system)
        self.assertIn('Review PRs in my repos', seen['prompt'])
        needs = r.json()['needs']
        self.assertEqual(
            [(n['kind'], n['label']) for n in needs],
            [('tracker', 'Jira'), ('chat', 'Slack or Teams')],
        )
        self.assertEqual(r.json()['draft']['triggers'][0]['kind'], 'mention')
        self.slack = True
        r, seen = self.ask(_draft(draft))
        self.assertIn('Slack: connected', seen['system'])
        self.assertEqual(r.json()['needs'], [])

    def test_connecting_a_tracker_clears_its_need_for_a_workspace_or_project_agent(self):
        from agentbuilder.models import Connection

        mock.patch('devtools.agents_sources.rows', REAL_ROWS).start()
        mock.patch('devtools.trackers._github_token', lambda p, w: 'ghp_x').start()
        labels = ('Linear', 'Jira', 'Issue tracker', 'GitHub Issues')
        needs = [{'kind': 'tracker', 'label': n, 'why': ''} for n in labels]

        def missing():
            out = []
            for where in ({'project_id': self.project.id}, {'project_id': None}):
                body = {**where, 'agent_id': self.agent['id'], 'form': {}, 'needs': needs}
                r = self.post('/api/agents/draft/needs/', body)
                self.assertEqual(r.status_code, 200, r.content)
                out.append([n['label'] for n in r.json()['needs'] if n['kind'] == 'tracker'])
            self.assertEqual(out[0], out[1])
            return out[0]

        # GitHub is connected, which is GitHub Issues and no other tracker.
        self.assertEqual(missing(), ['Linear', 'Jira', 'Issue tracker'])
        row = Connection(owner=self.user, workspace=self.project.workspace, integration='http',
                         name='Linear', public_config={
                             'transport': 'http', 'url': 'https://mcp.linear.app/mcp',
                             'preset': 'linear', 'auth': 'oauth'})  # fmt: skip
        row.save()
        self.assertEqual(missing(), ['Linear', 'Jira', 'Issue tracker'], 'a sign-in left half way')
        row.secret_config = {'oauth': {'access_token': 'lin', 'client_id': 'c'}}
        row.save()
        self.assertEqual(missing(), ['Jira'])

    def test_a_question_the_chat_cannot_show_is_left_out_and_the_rest_stay(self):
        good = {'id': 'q2', 'text': 'When?', 'options': [{'label': 'Daily'}, {'label': 'Hourly'}]}
        bad = {'id': 'q1', 'text': 'Which?', 'options': [{'label': 'Only one'}]}
        block = f'```varic-questions\n{json.dumps({"questions": [bad, good]})}\n```'
        out = self.ask(block)[0].json()
        self.assertEqual([q['id'] for q in out['questions']], ['q2'])
        self.assertEqual(out['problems'], [])
        answers = '```varic-answers\n{"answers": [{"id": "q2", "option": "b"}]}\n```'
        msgs = [{'role': 'user', 'text': 'Go'}, {'role': 'assistant', 'text': block},
                {'role': 'user', 'text': answers}]  # fmt: skip
        self.assertIn('When? -> Hourly', self.ask('ok', {'messages': msgs})[1]['prompt'])
        out = self.ask(f'```varic-questions\n{json.dumps({"questions": [bad]})}\n```')[0].json()
        self.assertIsNone(out['questions'])
        self.assertIn('questions came back broken', out['problems'][0])
        self.assertNotIn('bad_options', out['problems'][0])

    def test_a_dropped_trigger_or_rule_is_said_in_words(self):
        for t in (
            {'kind': 'cron', 'config': {'time': '09:00', 'prompt': 'x'}},
            {'kind': 'cron', 'cron': '0 9 * * *'},
        ):
            said = self.ask(_draft({'triggers': [t]}))[0].json()['problems']
            self.assertEqual(said, ["Skipped a trigger the agent can't use: every day at 09:00."])
        for t, want in (
            ({'kind': 'daily'}, "Skipped a trigger the agent can't use."),
            ({'kind': 'proactive', 'cron': '0 * * * *'}, "Skipped a trigger the agent can't use: "
             'every hour.'),
            ({'kind': 'cron', 'cron': '30 8 * * 1-5'}, "Skipped a trigger the agent can't use: "
             'weekdays at 08:30.'),
            ({'kind': 'cron', 'cron': '*/45 * * * *'}, "Skipped a trigger the agent can't use."),
            ({'kind': 'pull_request', 'config': {'repo': 'o/r'}}, "Skipped a trigger the agent "
             "can't use: a pull request opened."),
            ({'kind': 'webhook', 'config': {'github': {'event': 'release', 'repo': 'o/r'}}},
             'Skipped a webhook: Pick a pull request, a review, an issue or a push to main, and its repo as '
             'owner/name.'),
            ({'kind': 'schedule', 'config': {'cron': '0 99 * * *', 'prompt': 'x'}},
             'Skipped a schedule: Its times could not be read.'),
        ):  # fmt: skip
            with self.subTest(t=t):
                self.assertEqual(self.ask(_draft({'triggers': [t]}))[0].json()['problems'], [want])
        for t in ('daily', {'kind': {'a': 1}}, {'kind': 'cron', 'config': {'days': 5}}):
            said = self.ask(_draft({'triggers': [t]}))[0].json()['problems']
            self.assertIn("Skipped a trigger the agent can't use", said[0])
            self.assertNotIn('{', said[0])
        said = self.ask(_draft({'rules': [{'pattern': 'rm *', 'action': 'explode'}]}))[0].json()
        self.assertIn('rm *', said['problems'][0])
        self.assertNotIn('{', said['problems'][0])

    def test_a_setting_of_the_wrong_shape_is_a_sentence_never_an_exception(self):
        bad = {'x': 1}
        full = {'name': 'Fine', 'instructions': 'Do it.', 'tools': ['grep'], 'repos': ['o/web'],
                'sources': {'ids': ['7'], 'change': []}, 'rules': [], 'triggers': []}  # fmt: skip
        for key in (*full, 'summary', 'approvals', 'effort', 'model', 'network'):
            for value in (bad, [bad], 5, [5, None, [bad]], {'ids': bad, 'change': 7},
                          {'ids': [bad], 'change': [bad]}):  # fmt: skip
                with self.subTest(key=key, value=value):
                    out = self.ask(_draft({**full, key: value}))[0].json()
                    if key not in ('name', 'instructions'):
                        self.assertEqual(out['draft']['name'], 'Fine')
                    self.assertTrue(out['problems'])
                    said = json.dumps([out['problems'], out['draft']])
                    self.assertNotIn("'x'", said)
                    self.assertNotIn('"x"', said)
                    self.assertNotIn('not text', said)

    def test_one_unreadable_item_leaves_the_rest_of_its_list(self):
        bad = {'x': 1}
        draft = {'tools': ['read', bad], 'repos': ['o/web', bad], 'rules': [bad],
                 'sources': {'ids': [7, bad], 'change': []},
                 'triggers': [{'kind': 'webhook', 'config': {'github': {'event': bad, 'repo': bad}}},
                              {'kind': 'mention', 'config': {'prompt': 'p', 'channel_id': bad}}]}  # fmt: skip
        needs = [{'kind': 'source', 'label': bad, 'why': bad}, {'kind': bad},
                 {'kind': 'tracker', 'label': 'Jira', 'why': bad}]  # fmt: skip
        out = self.ask(_draft(draft, needs))[0].json()
        got = out['draft']
        self.assertEqual((got['tools'], got['repos'], 'rules' in got, got['sources']['ids']),
                         (['read', 'ls', 'find'], ['o/web'], False, ['7']))  # fmt: skip
        self.assertEqual(got['triggers'], [{'kind': 'mention', 'config': {'prompt': 'p'}}])
        self.assertEqual([(n['kind'], n['label'], n['why']) for n in out['needs']],
                         [('tracker', 'Jira', ''), ('chat', 'Slack or Teams', 'Its triggers listen in Slack or Teams.')])  # fmt: skip
        self.assertEqual(
            out['problems'],
            [
                'Skipped a tool that could not be read.',
                'Rules left as it is: one does not say allow, ask or block.',
                'Skipped a repo that could not be read.',
                'Skipped a source that could not be read.',
                'Skipped a webhook: Pick a pull request, a review, an issue or a push to main, and its repo as '
                'owner/name.',
            ],
        )

    def test_instructions_echoed_or_a_block_never_closed_stay_out_of_the_text(self):
        echo = 'END your message with ONE ```varic-questions block:'
        for raw, want in (
            (f'What should it watch?\n- To ask, {echo}', 'What should it watch?'),
            (f'Got it. {echo}\n```\nWhich repo?', 'Got it.\nWhich repo?'),
            ('Got it.\n```varic-questions block:\nwhich one', 'Got it.'),
            ('Got it.\n```varic-plan\nx\n```\nDone.', 'Got it.\nDone.'),
            ('Run it:\n```bash\nls\n```', 'Run it:\n```bash\nls\n```'),
        ):
            with self.subTest(raw=raw):
                self.assertEqual(self.ask(raw)[0].json()['text'], want)
        out = self.ask(f'{echo}\n{_questions(False)}')[0].json()
        self.assertEqual(out['text'], 'Two sources are connected.')
        self.assertEqual(len(out['questions']), 1)
        out = self.ask(echo)[0].json()
        self.assertEqual(out['text'], '')
        self.assertIn('reply came back broken', out['problems'][0])

    def test_two_questions_with_one_id_both_show_and_each_answer_finds_its_own(self):
        yes = [{'label': 'Yes'}, {'label': 'No'}]
        asked = [{'id': 'q1', 'text': 'Which repo?', 'options': [{'label': 'Web'}, {'label': 'Api'}]},
                 {'id': 'q1', 'text': 'May it edit?', 'options': yes}]  # fmt: skip
        block = f'```varic-questions\n{json.dumps({"questions": asked})}\n```'
        got = self.ask(block)[0].json()['questions']
        self.assertEqual([q['text'] for q in got], ['Which repo?', 'May it edit?'])
        first, second = (q['id'] for q in got)
        self.assertNotEqual(first, second)
        answers = json.dumps(
            {'answers': [{'id': first, 'option': 'b'}, {'id': second, 'option': 'a'}]}
        )
        msgs = [{'role': 'user', 'text': 'Go'}, {'role': 'assistant', 'text': block},
                {'role': 'user', 'text': f'```varic-answers\n{answers}\n```'}]  # fmt: skip
        prompt = self.ask('ok', {'messages': msgs})[1]['prompt']
        self.assertIn('Which repo? -> Api', prompt)
        self.assertIn('May it edit? -> Yes', prompt)

    def test_several_ais_and_none_on_the_form_is_no_need_the_chats_model_is_proposed(self):
        """No project, several AIs: the agent runs on the form's AI, else on the one answering."""
        logins = [{'id': 'openai'}, {'id': 'anthropic'}]
        here = {'project_id': None, 'model': 'gpt-x'}
        ask = mock.Mock(return_value=CompletionResult(_draft({'name': 'Reviewer', 'model': 'made-up'}),
                                                      'gpt-x'))  # fmt: skip
        owner = {'gpt-x': 'openai', 'lost-1': 'google'}
        with (mock.patch('devtools.agents_login.offered', lambda ctx: logins),
              mock.patch('devtools.utility_llm.asker', return_value=ask),
              mock.patch('devtools.model_catalog_gen.provider_for', owner.get)):  # fmt: skip
            out = self.ask('', {**here, 'form': {'model': '', 'provider': ''}})[0].json()
            self.assertEqual((out['needs'], out['problems']), ([], []))
            self.assertEqual((out['draft']['provider'], out['draft']['model']), ('openai', 'gpt-x'))
            form = {'model': 'lost-1', 'provider': 'google'}
            out = self.ask('', {**here, 'form': form})[0].json()
            self.assertEqual(out['draft']['model'], 'gpt-x')  # the form's is not connected
            form = {'model': 'claude-x', 'provider': 'anthropic'}
            out = self.ask('', {**here, 'form': form})[0].json()
            self.assertEqual(out['needs'], [])
            self.assertNotIn('provider', out['draft'])  # the form's works: it stays
            out = self.ask('', {**here, 'model': 'lost-1', 'form': {}})[0].json()
            self.assertEqual([n['kind'] for n in out['needs']], ['provider'])
            self.assertNotIn('model', out['draft'])

    def test_needs_are_rechecked_without_a_model_call(self):
        needs = [{'kind': 'slack', 'label': 'Slack', 'why': 'w'},
                 {'kind': 'source', 'label': 'Linear docs', 'why': ''},
                 {'kind': 'source', 'label': 'Sentry', 'why': ''}]  # fmt: skip
        body = {'project_id': self.project.id, 'agent_id': self.agent['id'], 'needs': needs,
                'form': {}}  # fmt: skip
        with mock.patch('llm_core.providers.vendor_complete.complete') as complete:
            before = self.post(f'{URL[:-5]}needs/', body).json()
            self.slack = True
            after = self.post(f'{URL[:-5]}needs/', body).json()
        complete.assert_not_called()
        self.assertEqual([n['label'] for n in before['needs']], ['Slack', 'Linear docs'])
        self.assertEqual([n['label'] for n in after['needs']], ['Linear docs'])
        self.assertEqual(set(after['connected']) - set(before['connected']), {'slack'})
        self.assertIn('source:7', before['connected'])
        self.assertEqual(self.ask('hi')[0].json()['connected'], after['connected'])
        other = {**body, 'agent_id': self.elsewhere('Elsewhere')['id']}
        self.assertEqual(self.post(f'{URL[:-5]}needs/', other).status_code, 404)

    def test_the_chosen_model_is_honoured_else_the_default_at_mid(self):
        _, seen = self.ask(_draft({}))
        self.assertEqual(seen['model'], utility_llm.model_at(self.project, 'mid'))
        cheap = utility_llm.model_at(self.project, 'cheap')
        r, seen = self.ask(_draft({}), {'model': cheap})
        self.assertEqual((seen['model'], r.json()['model']), (cheap, cheap))

    def test_no_ai_selected_is_a_400_with_the_refusal(self):
        self.project.model = ''
        self.project.save(update_fields=['model'])
        r, seen = self.ask(_draft({}))
        self.assertEqual((r.status_code, r.json()['detail'], seen), (400, NO_AI, {}))

    def test_another_tenants_agent_project_or_workspace_is_a_404(self):
        stranger = User.objects.create_user('stranger', 's@t.com', 'pw')
        theirs = mkproject(name='Q', owner=stranger, github_repo='x/y')
        r, _ = self.ask('', {'project_id': theirs.id})
        self.assertEqual(r.status_code, 404)
        r, _ = self.ask('', {'workspace_id': theirs.workspace_id})
        self.assertEqual(r.status_code, 404)
        other = self.elsewhere('Elsewhere')
        r, _ = self.ask('', {'agent_id': other['id']})
        self.assertEqual(r.status_code, 404)
        self.client.force_login(stranger)
        r, _ = self.ask('')
        self.assertEqual(r.status_code, 404)

    def test_the_transcript_is_bounded(self):
        r, _ = self.ask('', {'messages': [{'role': 'user', 'text': 'x' * 70_001}]})
        self.assertEqual(r.status_code, 422)
        r, _ = self.ask('', {'messages': []})
        self.assertEqual(r.status_code, 422)
