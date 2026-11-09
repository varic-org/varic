"""A credential given to setup becomes a project secret, reaches the next command, and is never
shown back -- not in a command's output, not in the person's own message as it goes out.

Same scripted-session harness as `test_conversation`: the fake model drives the REAL shell.

Run: PYTHONPATH=services python -m unittest setup_engine.tests.test_secrets -v
"""

from __future__ import annotations

import json
import unittest

from setup_core.redact import MASK
from setup_engine.tests import test_conversation as base


class SecretsTest(unittest.TestCase):
    setUp = base.ConversationTest.setUp
    _emit = base.ConversationTest._emit
    _conv = base.ConversationTest._conv
    _start = base.ConversationTest._start
    _wait = base.ConversationTest._wait

    def _wire(self):
        return json.dumps(self.events, default=str, ensure_ascii=False)

    def test_a_secret_typed_in_chat_is_saved_masked_and_seen_by_the_next_command(self):
        saved = {}
        replies = []

        def script(s, prompt):
            text, err = s.shell.call('save_secret', {'name': 'DB_PASS', 'value': 'correct-horse-9'})
            replies.append((text, err))
            replies.append(s.shell.call('run', {'argv': ['printenv', 'DB_PASS']}))
            return 'Saved it; connecting with correct-horse-9 now.'

        conv = self._conv(script, save_secret=lambda n, v: saved.update({n: v}))
        self._start(conv, 'the database password is correct-horse-9')
        self._wait('done')
        self.assertEqual(saved, {'DB_PASS': 'correct-horse-9'})
        self.assertFalse(replies[0][1], replies[0][0])
        self.assertNotIn('correct-horse-9', replies[0][0])
        out, err = replies[1]
        self.assertFalse(err, out)
        self.assertIn(MASK, out, 'the next command did not see the secret')
        self.assertNotIn('correct-horse-9', out)
        self.assertIn({'event': 'secret_saved', 'name': 'DB_PASS'}, self.events)
        self.assertIn(f'connecting with {MASK} now', self._wire())
        # Not even the echo of their own message, which goes out before anything saved it.
        self.assertNotIn('correct-horse-9', self._wire())

    def test_an_obvious_credential_in_a_message_is_masked_before_it_goes_out(self):
        conv = self._conv(lambda s, p: 'ok')
        self._start(conv)
        self._wait('done')
        conv.say('use GITHUB_TOKEN=ghp_abcdef123456 for the clone')
        said = self._wait('you_said')
        self.assertEqual(said['text'], f'use GITHUB_TOKEN={MASK} for the clone')
        self._wait('done', 2)
        # The model still gets the words: it needs the value once, to save it.
        self.assertIn('ghp_abcdef123456', self.sessions[0].prompts[-1])

    def test_a_step_id_cut_at_80_chars_never_carries_a_secret_tail(self):
        long_url = 'postgres://app:' + 'p' * 70 + '@db.internal:5432/app'

        def script(s, prompt):
            s.shell.call('run', {'argv': ['true', long_url, '-c', 'select 1']})
            return 'ok'

        conv = self._conv(script)
        self._start(conv)
        self._wait('done')
        ids = [e['id'] for e in self.events if str(e.get('event', '')).startswith('step_')]
        self.assertTrue(ids)
        self.assertFalse([i for i in ids if 'ppppp' in i], ids)

    def test_a_project_secret_is_masked_from_the_start(self):
        def script(s, prompt):
            return s.shell.call('run', {'argv': ['printenv', 'STRIPE_SECRET_KEY']})[0]

        conv = self._conv(script, env={'STRIPE_SECRET_KEY': 'sk_test_51abc', 'PORT': '3000'})
        self._start(conv)
        self._wait('done')
        self.assertNotIn('sk_test_51abc', self._wire())

    def test_a_secret_ask_saved_by_the_card_reaches_the_next_command_without_the_model(self):
        store = {}
        replies = []

        def script(s, prompt):
            if len(s.prompts) > 1:
                return 'ok'
            replies.append(
                s.shell.call(
                    'ask_user',
                    {
                        'kind': 'secret',
                        'name': 'STRIPE_KEY',
                        'question': 'Stripe test key -- checkout needs it',
                        'recommended': 'a test-mode key',
                    },
                )[0]
            )
            replies.append(s.shell.call('run', {'argv': ['printenv', 'STRIPE_KEY']})[0])
            return 'done'

        conv = self._conv(script, reload_env=lambda: dict(store))
        self._start(conv)
        ask = self._wait('needs_you')['ask']
        self.assertEqual((ask['kind'], ask['name']), ('secret', 'STRIPE_KEY'))
        self.assertIn('checkout', ask['why'])
        store['STRIPE_KEY'] = 'sk_test_zzzz9'  # the card PUT it to the project's app-env
        self.assertTrue(conv.answer(ask['id'], 'saved'))
        self._wait('done')
        self.assertIn('`STRIPE_KEY` is saved', replies[0])
        self.assertIn(MASK, replies[1])
        self.assertNotIn('sk_test_zzzz9', ''.join(replies) + self._wire())
        self.assertIn({'event': 'secret_saved', 'name': 'STRIPE_KEY'}, self.events)

    def test_a_value_typed_into_a_secret_card_is_saved_not_quoted(self):
        saved = {}

        def script(s, prompt):
            s.shell.call('ask_user', {'kind': 'secret', 'name': 'API_TOKEN', 'question': 'Token?'})
            return 'done'

        conv = self._conv(script, save_secret=lambda n, v: saved.update({n: v}))
        self._start(conv)
        ask = self._wait('needs_you')['ask']
        conv.answer(ask['id'], 'tok-1234567')
        self._wait('done')
        self.assertEqual(saved, {'API_TOKEN': 'tok-1234567'})
        answered = self._wait('answered')
        self.assertEqual(answered['value'], 'saved')
        self.assertNotIn('tok-1234567', self._wire())

    def test_a_malformed_name_is_refused(self):
        replies = []

        def script(s, prompt):
            replies.append(s.shell.call('save_secret', {'name': 'bad name', 'value': 'x' * 8}))
            return 'done'

        conv = self._conv(script)
        self._start(conv)
        self._wait('done')
        self.assertTrue(replies[0][1])


class OnlyThePersonsOwnValuesTest(unittest.TestCase):
    """`save_secret` is the model's door, so it only ever saves what the person typed: a value
    it read in the repository or on a page is not theirs. It adds names and never replaces one
    -- replacing goes through the secret card -- and never a name that changes how commands run."""

    setUp = base.ConversationTest.setUp
    _emit = base.ConversationTest._emit
    _conv = base.ConversationTest._conv
    _start = base.ConversationTest._start
    _wait = base.ConversationTest._wait

    def _save(self, first, name, value, **kw):
        saved, replies = {}, []

        def script(s, prompt):
            if len(s.prompts) == 1:
                replies.append(s.shell.call('save_secret', {'name': name, 'value': value}))
            return 'ok'

        conv = self._conv(script, save_secret=lambda n, v: saved.update({n: v}), **kw)
        self._start(conv, first)
        self._wait('done')
        return saved, replies[0], conv

    def test_a_value_the_person_never_typed_is_not_saved(self):
        saved, (text, err), conv = self._save('set it up', 'API_KEY', 'sk-from-the-readme-77')
        self.assertTrue(err)
        self.assertIn('was not typed in this chat', text)
        self.assertEqual(saved, {})
        self.assertNotIn('API_KEY', conv.env)

    def test_a_value_the_person_typed_is_saved(self):
        saved, (_text, err), _ = self._save(
            'use sk-mine-9911 as API_KEY', 'API_KEY', 'sk-mine-9911'
        )
        self.assertFalse(err)
        self.assertEqual(saved, {'API_KEY': 'sk-mine-9911'})

    def test_a_name_the_project_has_is_never_replaced_by_the_tool(self):
        saved, (text, err), conv = self._save(
            'use pg-new-4411 for it',
            'DATABASE_URL',
            'pg-new-4411',
            env={'DATABASE_URL': 'pg-old-2200'},
        )
        self.assertTrue(err)
        self.assertIn('kind "secret"', text)
        self.assertEqual(saved, {})
        self.assertEqual(conv.env['DATABASE_URL'], 'pg-old-2200')

    def test_a_name_that_changes_how_commands_run_is_never_saved(self):
        for name in ('NODE_OPTIONS', 'GIT_SSH_COMMAND', 'LD_PRELOAD', 'PYTHONPATH'):
            with self.subTest(name=name):
                self.events.clear()
                saved, (text, err), _ = self._save(
                    'set it to --require=/tmp/x.js', name, '--require=/tmp/x.js'
                )
                self.assertTrue(err)
                self.assertIn('changes how commands run', text)
                self.assertEqual(saved, {})

    def test_the_secret_card_may_replace_a_name_the_project_has(self):
        saved = {}

        def script(s, prompt):
            if len(s.prompts) == 1:
                s.shell.call(
                    'ask_user', {'kind': 'secret', 'name': 'DATABASE_URL', 'question': '?'}
                )
            return 'ok'

        conv = self._conv(
            script, save_secret=lambda n, v: saved.update({n: v}), env={'DATABASE_URL': 'old-9x'}
        )
        self._start(conv)
        ask = self._wait('needs_you')['ask']
        conv.answer(ask['id'], 'new-db-7788')
        self._wait('done')
        self.assertEqual(saved, {'DATABASE_URL': 'new-db-7788'})
        self.assertEqual(conv.env['DATABASE_URL'], 'new-db-7788')

    def test_the_card_is_never_offered_for_a_name_that_changes_how_commands_run(self):
        replies = []

        def script(s, prompt):
            if len(s.prompts) == 1:
                replies.append(
                    s.shell.call(
                        'ask_user', {'kind': 'secret', 'name': 'NODE_OPTIONS', 'question': '?'}
                    )
                )
            return 'ok'

        conv = self._conv(script)
        self._start(conv)
        self._wait('done')
        self.assertTrue(replies[0][1])
        self.assertFalse([e for e in self.events if e['event'] == 'needs_you'])

    def test_a_typed_value_for_a_name_the_project_has_is_asked_about_by_the_card(self):
        conv = self._conv(lambda s, p: 'ok')
        self._start(conv, 'here it is')
        self._wait('done')
        conv.say(f'DATABASE_URL={MASK}', kept=['DATABASE_URL'])
        self._wait('done', 2)
        told = self.sessions[0].prompts[-1]
        self.assertIn('DATABASE_URL', told)
        self.assertIn('already has', told)
        self.assertIn('kind "secret"', told)


if __name__ == '__main__':
    unittest.main()
