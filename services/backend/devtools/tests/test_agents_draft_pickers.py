"""Create via AI's questions answered in a picker of what is connected: repos and a Slack channel.
Run: infra/scripts/backend_tests.sh devtools.tests.test_agents_draft_pickers"""

import json
from unittest import mock

from django.test import tag

from devtools.tests import test_agents_draft as base


def _ask(*questions):
    return f'Hm.\n\n```varic-questions\n{json.dumps({"questions": list(questions)})}\n```'


def _answer(**answer):
    return f'```varic-answers\n{json.dumps({"answers": [{"id": "q1", **answer}]})}\n```'


def _q(*labels, **more):
    return {'id': 'q1', 'text': 'Which?', 'options': [{'label': x} for x in labels], **more}


@tag('desktop')
class PickerTests(base.DraftCase):
    def asked(self, *questions):
        return self.ask(_ask(*questions))[0].json()['questions']

    def after(self, question, answer, reply='ok', form=None):
        """The turn after `question` was answered with `answer`: (its reply, the prompt)."""
        msgs = [{'role': 'user', 'text': 'Go'}, {'role': 'assistant', 'text': _ask(question)},
                {'role': 'user', 'text': _answer(**answer)}]  # fmt: skip
        r, seen = self.ask(reply, {'messages': msgs, **({'form': form} if form else {})})
        return r.json(), seen['prompt']

    def test_a_recommendation_shows_with_or_without_a_reason(self):
        rec = lambda label, **more: {'label': label, 'recommended': True, **more}  # noqa: E731
        q = {'id': 'q1', 'text': 'When?', 'options': [rec('Daily'), {'label': 'Hourly'}]}
        got = self.asked(q)[0]['options']
        self.assertEqual(
            [(o['recommended'], o['evidence']) for o in got], [(True, ''), (False, '')]
        )
        q['options'] = [rec('Daily', evidence='You said so'), rec('Hourly')]
        one, several = self.asked(q, {**q, 'id': 'q2', 'multi': True})
        self.assertEqual([o['recommended'] for o in one['options']], [False, False])
        self.assertEqual([o['recommended'] for o in several['options']], [True, True])
        repos = self.asked({**q, 'kind': 'repos', 'options': [rec('o/web'), {'label': 'o/r'}]})[0]
        self.assertEqual([o['recommended'] for o in repos['options']], [True, False])
        prompt = self.after({**q, 'options': [rec('Daily'), {'label': 'Hourly'}]}, {'option': 'a'})[
            1
        ]
        self.assertIn('Daily — recommended\n', prompt)

    def test_a_repos_question_stands_with_no_option_one_or_only_connected_ones(self):
        for labels, want in (((), []), (('o/web',), ['o/web']), (('evil/x', 'o/r'), ['o/r'])):
            q = self.asked(_q(*labels, kind='repos'))[0]
            self.assertEqual((q['kind'], q['multi']), ('repos', True))
            self.assertEqual([o['label'] for o in q['options']], want)

    def test_options_that_are_all_connected_repos_make_a_repos_question_and_words_never_do(self):
        self.assertEqual(self.asked(_q('o/r', 'o/web'))[0]['kind'], 'repos')
        q = {**_q('o/r', 'All of them'), 'text': 'Which repos?'}
        self.assertNotIn('kind', self.asked(q)[0])

    def test_every_repo_picked_reaches_the_model_past_the_option_cap(self):
        names = [f'o/r{i}' for i in range(8)]
        rows = {'connected': True, 'repos': [{'full_name': n, 'private': False} for n in names]}
        with mock.patch('devtools.agents_github.listed', lambda ctx: rows):
            out, prompt = self.after(
                _q('o/r0', kind='repos'), {'repos': names}, base._draft({'repos': names})
            )
        self.assertIn(f'Which? -> {", ".join(names)}', prompt)
        self.assertEqual((out['draft']['repos'], out['problems']), (names, []))
        self.assertIn('Which? -> skipped', self.after(_q(kind='repos'), {'skip': True})[1])

    def test_a_picked_channel_reaches_the_drafts_trigger_and_an_invented_one_never_does(self):
        self.slack = True
        ask = _q('#general', kind='channel')
        self.assertEqual(self.asked(ask)[0]['options'], [])
        pick = {'channel': {'id': 'C1', 'name': 'eng'}}
        placed = {'channel_id': 'C1', 'channel_name': 'eng'}
        for config in ({'channel_id': 'C1'}, {}, {'channel_id': 'C404', 'channel_name': 'made-up'}):
            draft = base._draft({'triggers': [{'kind': 'mention', 'config': config}]})
            out, prompt = self.after(ask, pick, draft)
            self.assertIn("Which? -> '#eng' (channel_id 'C1')", prompt)
            self.assertEqual(out['draft']['triggers'], [{'kind': 'mention', 'config': placed}])
        for made_up in ('C404', '*'):
            config = {'channel_id': made_up, 'channel_name': 'made-up'}
            draft = base._draft({'triggers': [{'kind': 'mention', 'config': config}]})
            out = self.after(ask, {'skip': True}, draft)[0]
            self.assertEqual(out['draft']['triggers'], [{'kind': 'mention', 'config': {}}])

    def test_the_channel_of_a_trigger_already_on_the_form_stays(self):
        config = {'channel_id': 'C9', 'channel_name': 'ops'}
        trigger = {'kind': 'mention', 'config': config}
        draft = base._draft({'triggers': [{'kind': 'mention', 'config': {'channel_id': 'C9'}}]})
        out = self.ask(draft, {'form': {'triggers': [trigger]}})[0].json()
        self.assertEqual(out['draft']['triggers'], [trigger])

    def test_it_posts_only_in_picked_channels_and_a_trigger_does_not_take_one_of_them(self):
        self.slack = True
        ask, pick = _q(kind='channel'), {'channel': {'id': 'C1', 'name': 'eng'}}
        mention = {'kind': 'mention', 'config': {}}
        draft = base._draft({'posts_to': ['C1', 'C404'], 'triggers': [mention]})
        out = self.after(ask, pick, draft)[0]
        eng = {'app': 'slack', 'id': 'C1', 'name': 'eng'}
        self.assertEqual(out['draft']['posts_to'], [eng])
        self.assertEqual(out['draft']['triggers'], [mention])
        self.assertIn('Dropped a channel to post in that you did not pick.', out['problems'])
        kept = self.ask(base._draft({'posts_to': ['C1']}), {'form': {'posts_to': [eng]}})[0].json()
        self.assertEqual(kept['draft']['posts_to'], [eng])

    def test_a_channel_may_be_watched_for_alerts_and_a_watch_says_what_for(self):
        self.slack = True
        watch = {'kind': 'watch', 'config': {'prompt': 'New Sentry errors: say the likely cause.'}}
        blank = {'kind': 'watch', 'config': {'prompt': ' '}}
        out = self.ask(base._draft({'triggers': [watch, blank]}))[0].json()
        self.assertEqual(out['draft']['triggers'], [watch])
        self.assertEqual(
            out['problems'], ['Skipped a watched Slack channel: Say what to watch for.']
        )

    def test_unreadable_picks_are_a_skip_never_an_exception(self):
        for bad in (
            {'repos': [1, None]},
            {'repos': 'o/r'},
            {'channel': {'id': []}},
            {'channel': 7},
        ):
            self.assertIn('Which? -> skipped', self.after(_q(kind='repos'), bad)[1])
