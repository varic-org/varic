"""Create via AI never opens an agent up unsaid (R869): what the model is told of each setting, and
the person's rules, approvals and long chats. Run:
infra/scripts/backend_tests.sh devtools.tests.test_agents_draft_safety"""

import json

from django.test import tag

from agents_core import gate
from devtools import agents_draft, agents_draft_prompt
from devtools.agents_draft import MOST_REPLY
from devtools.agents_draft_context import SAID, catalogue
from devtools.connection_scope import SYSTEM
from devtools.models import Agent
from devtools.tests import test_agents_draft as base

BLOCK = {'pattern': 'git push*', 'action': 'block'}
ALLOW = {'pattern': 'npm test*', 'action': 'allow'}


class ApprovalWords(base.DraftCase):
    def decided(self, approvals):
        """What the gate does with a call a rule would ask about, nobody there to answer."""
        steps = []
        g = gate.Gate([], lambda kind, *_: steps.append(kind))
        g.allow_all = approvals == 'all'
        self.addCleanup(g.close)
        with base.mock.patch.object(gate, 'POLL_S', 0):
            return g.ask({'tool': 'bash', 'input': {'command': 'git push'}})['decision']

    def test_the_model_is_told_what_the_gate_does(self):
        self.assertEqual((self.decided('ask'), self.decided('all')), ('wait', 'allow'))
        self.assertIn('waits for the person', SAID['ask'])
        self.assertIn('"Ask me before changes" is ask', SAID['ask'])
        self.assertIn('nothing a rule would ask about asks', SAID['all'])
        self.assertIn('only when the person explicitly asks for no approvals', SAID['all'])
        said = catalogue()
        for line in SAID.values():
            self.assertIn(line, said)
        self.assertNotIn('asks before every change', said)
        self.assertIn('only for an agent in a project', said)


@tag('desktop')
class RuleTests(base.DraftCase):
    def rules(self, had, draft, text='Review my PRs', **more):
        Agent.objects.filter(pk=self.agent['id']).update(rules=had)
        body = {'messages': [{'role': 'user', 'text': text}]}
        out = self.ask(base._draft({'rules': draft, **more}), body)[0].json()
        return out['draft'], out['problems']

    def test_one_invalid_rule_leaves_the_whole_setting_out(self):
        for bad in ({'pattern': 'rm *', 'action': 'explode'}, {'action': 'block'}, 'x', None):
            draft, problems = self.rules([BLOCK], [ALLOW, bad])
            self.assertNotIn('rules', draft)
            self.assertIn('Rules left as it is: one does not say', problems[0])

    def test_an_unblock_of_the_wrong_shape_is_not_a_setting_to_report(self):
        self.assertEqual(self.rules([], [ALLOW], unblock=''), ({'rules': [ALLOW]}, []))

    def test_it_is_told_auto_asks_when_there_is_no_decision_model(self):
        for kind, told in (('', True), ('jev', False)):
            with base.mock.patch('devtools.decide.which', return_value=(kind, '', '')):
                system = self.ask(base._draft({}))[1]['system']
            self.assertEqual('Decision model: NOT connected' in system, told)

    def test_long_instructions_never_hide_the_rules_from_it(self):
        form = {'instructions': 'x' * 9000, 'rules': [ALLOW], 'triggers': []}
        said = agents_draft_prompt.shown(form)
        self.assertIn('npm test*', said)
        self.assertIn('1000 more characters', said)
        self.assertEqual(
            json.loads(agents_draft_prompt.shown({'instructions': 'short'})),
            {'instructions': 'short'},
        )

    def test_a_time_zone_that_is_a_folder_is_an_unknown_one(self):
        day = {'kind': 'schedule', 'config': {'prompt': 'p', 'time': '09:00', 'tz': 'US'}}
        out = self.ask(base._draft({'triggers': [day]}))[0]
        self.assertEqual(out.status_code, 200, out.content)
        self.assertEqual(out.json()['draft']['triggers'], [])
        self.assertIn('US', out.json()['problems'][0])

    def test_the_ai_is_judged_on_the_worker_the_agent_runs_on(self):
        agent = Agent(workspace=self.project.workspace, box=self.box)
        with base.mock.patch('devtools.agents_draft.live') as live:
            agents_draft._live(None, agent, 'm', {}, SYSTEM)
        self.assertEqual(live.call_args.args[0].box, self.box)

    def test_a_block_rule_the_draft_leaves_out_stays_and_says_so(self):
        draft, problems = self.rules([BLOCK], [ALLOW])
        self.assertEqual(draft['rules'], [BLOCK, ALLOW])
        self.assertNotIn('unblock', draft)
        self.assertIn('Kept your Block rule for git push*', problems[0])

    def test_the_models_word_alone_never_drops_it(self):
        self.assertEqual(self.rules([BLOCK], [], unblock=['git push*'])[0], {'rules': [BLOCK]})

    def test_asked_in_the_chat_it_goes_and_the_draft_names_it(self):
        for text in ('Let it git push on its own', 'Remove my block rule'):
            draft, problems = self.rules([BLOCK], [ALLOW], text, unblock=['git push*'])
            self.assertEqual(draft, {'rules': [ALLOW], 'unblock': ['git push*']}, text)
            self.assertEqual(problems, [])

    def test_nothing_new_goes_ahead_of_a_kept_block(self):
        every = {'pattern': '*', 'action': 'allow'}
        docs = {'pattern': 'git push origin docs', 'action': 'allow'}
        self.assertEqual(self.rules([BLOCK], [every, BLOCK])[0]['rules'], [BLOCK, every])
        self.assertEqual(self.rules([docs, BLOCK], [every, docs])[0]['rules'], [docs, BLOCK, every])

    def test_a_triggers_own_approvals_are_never_proposed(self):
        config = {'prompt': 'x', 'time': '09:00', 'approvals': 'all'}
        triggers = [{'kind': 'schedule', 'config': config}]
        out = self.ask(base._draft({'triggers': triggers}))[0].json()
        self.assertEqual(out['draft']['triggers'][0]['config'], {'prompt': 'x', 'time': '09:00'})


@tag('desktop')
class LongChatTests(base.DraftCase):
    def test_the_longest_reply_is_sent_back_as_it_was(self):
        long = base._draft({'name': 'R', 'instructions': 'x' * 30_000})
        for reply in (long, 'y' * (MOST_REPLY + 10_000)):
            raw = self.ask(reply)[0].json()['raw']
            self.assertEqual(raw, reply[:MOST_REPLY])
            msgs = [{'role': 'user', 'text': 'Go'}, {'role': 'assistant', 'text': raw},
                    {'role': 'user', 'text': 'Shorter'}]  # fmt: skip
            self.assertEqual(self.ask('ok', {'messages': msgs})[0].status_code, 200)

    def test_a_list_of_every_repo_is_an_answer_it_takes(self):
        repos = [f'acme-industries-international/{"service" * 9}-{i}' for i in range(100)]
        answer = f'```varic-answers\n{json.dumps({"answers": [{"id": "q1", "repos": repos}]})}\n```'
        self.assertGreater(len(answer), 8000)
        msgs = [{'role': 'user', 'text': answer}]
        self.assertEqual(self.ask('ok', {'messages': msgs})[0].status_code, 200)
