"""What a person in a Slack channel actually experiences: seen, then answered, then told
the detail only if they ask for it.

Three changes are pinned here, all of them found by running real mentions against a real
project and reading what came back.

1. **Nothing acknowledged the mention.** The thread went quiet for ~40 seconds and then
   answered. The two lane acks only fired AFTER the classifier, and the question and
   clarify lanes had none at all. A 👀 on the message that asked now lands first, on every
   lane — and degrades to a posted sentence on a workspace whose token predates the
   `reactions:write` scope, because an install that keeps working beats a migration.
2. **The answer was written for an engineer.** Root spans, `INSERT orders` child spans and
   release ids, to a question asked in a product channel.
3. **The technical version had nowhere to live.** It does now: one model call writes both
   registers, the plain one is posted, and the other is revealed to the one person who
   presses the button — ephemerally, so the thread is not made to scroll past it.

NO MODEL RUNS HERE. The shapes are hermetic: what the model must SAY lives in the
`Answer in a thread` skill body and the answerer's brief, and only a real run proves those
(docs/BUILDING_SMART_FEATURES.md R1). What is provable here is every wire between them.

Run:
    bash infra/scripts/backend_tests.sh agentbuilder.tests.test_slack_answers
"""

import json
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.test import SimpleTestCase, TestCase

from devtools.factories import workspace_for
from devtools.models import Project

from .. import debug_reply, slack, slack_seed
from ..contracts import NodeContext
from ..models import Connection, WorkflowRun
from ..run_builder import ActionExec

_NODES = {n['id']: n for n in slack_seed._SLACK_NODES}
_EDGES = slack_seed._SLACK_EDGES


class _SlackActionBase(TestCase):
    def setUp(self):
        self.user = get_user_model().objects.create_user(username='dev', password='pw')
        self.project = Project.objects.create(
            workspace=workspace_for(self.user), name='p', owner=self.user
        )
        conn = Connection.objects.create(
            workspace=self.project.workspace,
            owner=self.user,
            integration='slack',
            name='ws',
            public_config={'team_id': 'T1', 'channels': ['C1']},
        )
        conn.secret_config = {'bot_token': 'xoxb-1'}
        conn.save()
        self.run = WorkflowRun.objects.create(owner=self.user, project=self.project)
        self.exec = ActionExec(self.project, lambda cid=None, **kw: None)

    def _ctx(self, node_id, cfg):
        return NodeContext(node_id=node_id, node_type='action', config=cfg, inputs={}, run=self.run)

    def _ack_cfg(self, **over):
        return {**dict(_NODES['ack']['config']['cfg']), 'channel': 'C1', 'ts': '9', **over}


class TheAnswerIsPlainAndTheDetailIsOnAButton(_SlackActionBase):
    ANSWER = {
        'answer': 'About a quarter of checkouts are failing right now.',
        'technical': '~25% of POST /checkout root spans return 500 (cart.ts:41).',
        'output': 'About a quarter of checkouts are failing right now.',
    }

    def _reply_cfg(self, inp, **over):
        return {
            **dict(_NODES['respondreply']['config']['cfg']),
            'channel': 'C1',
            'thread_ts': '9',
            'input': inp,
            **over,
        }

    def test_the_plain_half_posts_and_the_technical_half_does_not(self):
        with patch('agentbuilder.slack.SlackClient') as C:
            self.exec.run(self._ctx('respondreply', self._reply_cfg(self.ANSWER)))
        text = C.return_value.post_message.call_args[0][1]
        self.assertIn('About a quarter of checkouts are failing', text)
        self.assertNotIn('POST /checkout', text)

    def test_the_button_resolves_to_the_right_run_and_node(self):
        with patch('agentbuilder.slack.SlackClient') as C:
            self.exec.run(self._ctx('respondreply', self._reply_cfg(self.ANSWER)))
        blocks = C.return_value.post_message.call_args[1]['blocks']
        button = blocks[1]['elements'][0]
        self.assertEqual(button['action_id'], slack.SHOW_DETAILS_ACTION)
        self.assertEqual(slack.parse_details_value(button['value']), (self.run.id, 'respondreply'))

    def test_the_step_republishes_the_detail_so_the_button_has_something_to_read(self):
        with patch('agentbuilder.slack.SlackClient'):
            out = self.exec.run(self._ctx('respondreply', self._reply_cfg(self.ANSWER)))
        self.assertEqual(out['details'], self.ANSWER['technical'])

    def test_no_detail_means_no_button(self):
        """A button that reveals an empty string is worse than no button, and it is the one
        thing a reader cannot find out without pressing it."""
        with patch('agentbuilder.slack.SlackClient') as C:
            self.exec.run(
                self._ctx('respondreply', self._reply_cfg({'answer': 'yes', 'output': 'yes'}))
            )
        self.assertIsNone(C.return_value.post_message.call_args[1].get('blocks'))

    def test_a_malformed_button_value_is_refused_rather_than_guessed(self):
        for bad in ('', 'nope', '12', 'x|node', '12|a.b', None):
            self.assertIsNone(slack.parse_details_value(bad))


class _DiagReplyCase:
    @staticmethod
    def build(case, out):
        return NodeContext(
            node_id='dar_diagreply',
            node_type='action',
            config={
                **dict(_NODES['dar_diagreply']['config']['cfg']),
                'channel': 'C1',
                'thread_ts': '9',
                'body': out['report'],
                'input': out,
            },
            inputs={},
            run=case.run,
        )


class TheDebugDiagnosisGetsTheSameTreatment(_SlackActionBase):
    OUT = {
        'headline': 'orders INSERT fails: the idempotency key outgrew its column',
        'diagnosis': 'The key is longer than the column allows, so every write is rejected.',
        'confidence': 'confirmed',
        'evidence': ['every failing INSERT span carries sqlstate=22001 (Honeycomb)'],
        'suspected_files': ['packages/idempotency/key.py (build_key)'],
        'not_reached': ['Sentry — turned off in Integrations'],
    }

    def test_the_posted_half_is_the_headline_and_what_was_not_checked(self):
        """`not_reached` stays in the message on purpose: a caveat behind a button is a
        caveat nobody reads, and it is the one fact that outranks the model's own
        confidence (R330)."""
        plain = debug_reply.report(self.OUT)
        self.assertTrue(plain.startswith(f'*{self.OUT["headline"]}*'))
        self.assertIn("Couldn't check:\n• Sentry — turned off in Integrations", plain)
        self.assertNotIn('sqlstate', plain)
        self.assertNotIn('key.py', plain)
        self.assertNotIn('confirmed', plain)

    def test_the_button_half_carries_the_evidence_the_suspects_and_the_confidence(self):
        detail = debug_reply.detail(self.OUT)
        self.assertIn('confirmed', detail)
        self.assertIn('• packages/idempotency/key.py (build_key)', detail)
        self.assertIn('• every failing INSERT span carries sqlstate=22001 (Honeycomb)', detail)

    def test_the_seed_binds_both_halves(self):
        """The plain half is no longer BOUND — `_slack_body` reads `report` off the step
        above, so a step that could not produce one degrades to a worse sentence instead of
        to no reply at all. The button half is still a field name, as it always was."""
        from ..helpers import _slack_body

        cfg = _NODES['dar_diagreply']['config']['cfg']
        self.assertNotIn('body', cfg)
        self.assertEqual(cfg['details_field'], 'detail')
        composed = debug_reply.with_report(self.OUT)
        self.assertEqual(_slack_body(composed), composed['report'])

    def test_the_diagnosis_reply_really_draws_the_button_from_the_investigators_output(self):
        """The seed says `details_field: 'detail'`; this proves the field is one the
        investigating step actually publishes. `detail` is composed by `debug_reply`, not
        declared by the skill, so nothing in the seed tests would notice it disappearing —
        the same blind spot that hid `report` and `headline` before them."""
        out = debug_reply.with_report(self.OUT)
        ctx = _DiagReplyCase.build(self, out)
        with patch('agentbuilder.slack.SlackClient') as C:
            posted = self.exec.run(ctx)
        text = C.return_value.post_message.call_args[0][1]
        self.assertIn(self.OUT['headline'], text)
        self.assertNotIn('sqlstate', text)
        blocks = C.return_value.post_message.call_args[1]['blocks']
        self.assertEqual(blocks[1]['elements'][0]['value'], f'{self.run.id}|dar_diagreply')
        self.assertIn('sqlstate', posted['details'])

    def test_the_standalone_debug_default_binds_them_too(self):
        """The Slack lane is a COPY of that default's steps, so a treatment applied to one
        and not the other is the drift `test_slack_debug_lane` exists to catch."""
        from ..debug_seed import _DEBUG_NODES

        cfg = next(n for n in _DEBUG_NODES if n['id'] == 'diagreply')['config']['cfg']
        self.assertNotIn('body', cfg)
        self.assertEqual(cfg['details_field'], 'detail')


class TheAnswererIsWrittenForANonEngineer(SimpleTestCase):
    def test_the_brief_asks_for_plain_words_and_names_what_to_leave_out(self):
        brief = slack_seed._RESPOND_INSTRUCTIONS
        self.assertIn('DOES NOT READ CODE', brief)
        for banned in ('file paths', 'status codes'):
            self.assertIn(banned, brief)
        # plain is not vaguer — the brief must say so, or "plain" quietly becomes "say
        # less", which is a worse answer wearing better manners
        self.assertIn('vaguer', brief)
        self.assertNotIn('among your tools', brief)

    def test_the_plain_default_survives_the_exception_that_now_qualifies_it(self):
        """THE RISK OF THE 2026-09-14 FIX, named. The style rule was unconditional and
        outranked the user: "@varic can you give technical details" got the plain answer
        back, near-verbatim, because the ask arrives as DATA and the rule arrives as
        INSTRUCTION. Conditioning it is the fix — DELETING it would be a regression of R341,
        which is the whole point of the feature.

        A WIRE TEST AND NOTHING MORE. Whether the model actually honours the exception is a
        real-model question (docs/BUILDING_SMART_FEATURES.md R1); what is provable here is
        that the default is still stated, that the exception is keyed on the REQUEST rather
        than on the thread, and that both planes' briefs and the skill body agree."""
        from ..default_skills import DEFAULT_SKILLS

        skill = next(s for s in DEFAULT_SKILLS if s['name'] == 'Answer in a thread')['body']
        for text, where in ((slack_seed._RESPOND_INSTRUCTIONS, 'brief'), (skill, 'skill')):
            # the default is still there and still concrete
            self.assertIn('file paths', text, where)
            # …and it is now qualified, by what the REQUEST asked for
            self.assertIn('technical details', text, where)
            self.assertIn('REQUEST', text, where)
            # one ask does not make the whole thread technical
            self.assertIn('not the thread', text, where)

    def test_ONE_call_produces_both_registers(self):
        """A second call would be the same investigation bought twice. The contract is what
        makes one enough."""
        cfg = _NODES['respond']['config']['cfg']
        self.assertEqual(cfg['_seed_skill'], 'Answer in a thread')
        from ..default_skills import DEFAULT_SKILLS

        skill = next(s for s in DEFAULT_SKILLS if s['name'] == 'Answer in a thread')
        self.assertEqual(skill['returns'], ['answer:text', 'technical:text'])

    def test_every_seeded_agent_step_may_read_the_repo(self):
        """Reading the repo is on by default for every agent step. The
        answer step had the project's sources and no way to open a file, and said so — "I
        don't have read_file available to inspect the code directly".

        THE THREE REVIEW LENSES ARE THE ONE CARVE-OUT, and it is honesty rather than a
        smaller grant: a lens is fed grouped files that carry a diff and holds a rubric
        declaring `findings[]`, so it runs through the review layer, which has no tool loop.
        `read_file` there would draw a capability on the canvas, emit `tools_unavailable` on
        every run, and do nothing — a control that looks like it does something and does
        nothing, which is precisely what the sources decision refused.

        Named rather than inferred, because the inference is not available here: `agree`
        holds a findings rubric too and is NOT a reviewer, since the fan-in dict it receives
        carries no diff. Only a run can tell those two apart, so the list is explicit and
        the reason is asserted beside it."""
        from ..default_workflows import _LENSES, DEFAULT_WORKFLOWS

        lenses = {nid for nid, _label, _skill in _LENSES}
        for tpl in DEFAULT_WORKFLOWS:
            for node in tpl['nodes']:
                if node.get('type') != 'agent':
                    continue
                cfg = (node.get('config') or {}).get('cfg') or {}
                where = f'{tpl["seed_key"]}/{node["id"]}'
                if node['id'] in lenses:
                    self.assertNotIn(
                        'tools', cfg, f'{where} is a reviewer and cannot be offered tools'
                    )
                    continue
                tools = json.loads(cfg.get('tools') or '[]')
                self.assertIn('read_file', tools, f'{where} cannot read the repo')
                # THE INVARIANT, NOT THE LIST. A step that can open a file by path must
                # also be able to find out which paths exist: guessing was the whole of
                # R345, and it is not a property of these node ids — a seed added next
                # month with `read_file` alone would reintroduce it in a place no
                # hardcoded id covers.
                self.assertIn('list_files', tools, f'{where} can open a path but cannot find one')

    def test_the_carve_out_is_exactly_the_three_lenses_and_they_ARE_reviewers(self):
        """Named, so widening it is a diff somebody has to justify — and justified, so it
        cannot become "whatever we forgot"."""
        from ..default_skills import DEFAULT_SKILLS
        from ..default_workflows import _LENSES, DEFAULT_WORKFLOWS

        toolless = {
            f'{tpl["seed_key"]}/{n["id"]}'
            for tpl in DEFAULT_WORKFLOWS
            for n in tpl['nodes']
            if n.get('type') == 'agent'
            and 'tools' not in ((n.get('config') or {}).get('cfg') or {})
        }
        self.assertEqual(
            toolless, {'pr_review/correctness', 'pr_review/security', 'pr_review/structure'}
        )
        # and each of them really is a reviewer: findings[] rubric, fed the grouped diff
        by_name = {s['name']: s for s in DEFAULT_SKILLS}
        for nid, _label, skill in _LENSES:
            self.assertIn('findings[]', by_name[skill].get('returns') or [], nid)
            node = next(
                n
                for t in DEFAULT_WORKFLOWS
                if t['seed_key'] == 'pr_review'
                for n in t['nodes']
                if n['id'] == nid
            )
            self.assertEqual(node['config']['cfg']['input'], '{{ group.groups }}')


class NothingStructuredEverReachesTheChannel(_SlackActionBase):
    """The worst thing this change could have shipped, and it nearly did.

    `_slack_body` fell through to `_text_of` → `_summarize` → `json.dumps` for any dict with
    no readable text key. A shaped answerer that returned a blank `answer` therefore posted
    its WHOLE output dict into the public channel as JSON — the technical half this change
    exists to keep behind a button, the file paths, the identifiers, everything — with the
    button drawn on top of it.
    """

    def _post(self, out):
        cfg = {
            **dict(_NODES['respondreply']['config']['cfg']),
            'channel': 'C1',
            'thread_ts': '9',
            'input': out,
        }
        with patch('agentbuilder.slack.SlackClient') as C:
            self.exec.run(self._ctx('respondreply', cfg))
        return C.return_value.post_message.call_args

    def test_an_empty_answer_posts_prose_and_no_json(self):
        for out in (
            {'answer': '', 'technical': 'cart.ts:41 indexes items[0]', 'output': ''},
            {'answer': '   ', 'technical': 'cart.ts:41 indexes items[0]', 'output': '  '},
            {'answer': '', 'technical': '', 'output': ''},
        ):
            with self.subTest(answer=repr(out['answer'])):
                text = self._post(out)[0][1]
                self.assertIn("couldn't put an answer together", text)
                for leak in ('{', '"technical"', 'cart.ts', 'items[0]'):
                    self.assertNotIn(leak, text, f'{leak!r} leaked into the channel')

    def test_a_diagnosis_step_that_returned_nothing_leaks_nothing_either(self):
        """Same root, worse blast radius: the debug lane's output carries the evidence and
        the suspected files, and `with_report` is a no-op without a diagnosis — so the dump
        would have been the whole finding."""
        out = {
            'evidence': ['sqlstate=22001 on every failing INSERT (Honeycomb)'],
            'suspected_files': ['packages/idempotency/key.py'],
            'confidence': 'confirmed',
        }
        text = self._post(out)[0][1]
        self.assertIn("couldn't put an answer together", text)
        for leak in ('sqlstate', 'key.py', 'confirmed', '['):
            self.assertNotIn(leak, text)

    def test_no_button_is_drawn_over_the_fallback_sentence(self):
        """Offering the engineering half beside an apology is worse than offering neither —
        the button would be the only part of the message with anything behind it."""
        call = self._post({'answer': '', 'technical': 'cart.ts:41', 'output': ''})
        self.assertIsNone(call[1].get('blocks'))

    def test_a_real_answer_is_untouched(self):
        call = self._post(
            {
                'answer': 'A quarter of checkouts fail.',
                'technical': 'cart.ts:41',
                'output': 'A quarter of checkouts fail.',
            }
        )
        self.assertEqual(call[0][1], 'A quarter of checkouts fail.')
        self.assertIsNotNone(call[1]['blocks'])

    def test_a_long_answer_is_clipped_the_SAME_way_with_or_without_a_button(self):
        """It was clipped at 2900 only on the branch that drew a button, so whether the
        model produced a second field decided whether its first one arrived whole — and the
        cut was silent either way."""
        long = 'y' * 9000
        with_button = self._post({'answer': long, 'technical': 't', 'output': long})
        without = self._post({'answer': long, 'output': long})
        self.assertEqual(with_button[0][1], without[0][1])
        self.assertIn('truncated', without[0][1])
        self.assertLess(len(without[0][1]), 3100)


class AnUnreachableSourceIsNamedOnTheANSWERLaneToo(SimpleTestCase):
    """R330 says the thread says it in words. The debug lane got that on day one and the
    answer lane never did, so a run whose Sentry connection was dead read word for word
    like a run where everything answered."""

    def test_the_posted_answer_names_what_could_not_be_checked(self):
        got = debug_reply.with_report(
            {
                'answer': 'About a quarter of checkouts are failing.',
                'technical': 'cart.ts:41',
                'not_reached': ['Sentry — turned off in Integrations'],
            }
        )
        self.assertIn("Couldn't check:\n• Sentry — turned off in Integrations", got['answer'])
        self.assertEqual(got['answer'], got['output'], 'the posted field must carry it too')
        # …and never in the half behind the button
        self.assertNotIn("Couldn't check", got['technical'])

    def test_a_run_that_reached_everything_says_nothing_about_it(self):
        got = debug_reply.with_report({'answer': 'All good.', 'not_reached': []})
        self.assertEqual(got['answer'], 'All good.')
        self.assertNotIn('[]', got['answer'])

    def test_composing_twice_does_not_say_it_twice(self):
        """The local plane composes through `with_report` twice — once in `_shaped`, once in
        the `finish` after it — and only the second sees the resolver's list."""
        once = debug_reply.with_report({'answer': 'A.', 'not_reached': ['Sentry — off']})
        twice = debug_reply.with_report(once)
        self.assertEqual(once['answer'], twice['answer'])
        self.assertEqual(twice['answer'].count("Couldn't check"), 1)
