"""A secret given to setup is never shown back: not in a command's output, not in the person's
own message as the transcript keeps it.

Run: PYTHONPATH=services python -m unittest setup_core.tests.test_redact -v
"""

from __future__ import annotations

import unittest

from setup_core.redact import MASK, Redactor


class KnownValuesTest(unittest.TestCase):
    def test_a_saved_value_is_masked_wherever_it_appears(self):
        r = Redactor()
        r.add('s3cr3t-pw', sure=True)
        self.assertEqual(r.text('connecting with s3cr3t-pw now'), f'connecting with {MASK} now')

    def test_a_project_value_is_masked_only_when_its_name_says_secret(self):
        r = Redactor()
        r.seed({'PORT': '3000', 'DB_HOST': 'localhost', 'STRIPE_SECRET_KEY': 'sk_live_abc123'})
        self.assertEqual(
            r.text('localhost:3000 with sk_live_abc123'), f'localhost:3000 with {MASK}'
        )

    def test_a_tiny_value_is_never_masked_everywhere(self):
        r = Redactor()
        r.add('ab', sure=True)
        self.assertEqual(r.text('about abc'), 'about abc')

    def test_events_are_masked_deeply_and_the_original_is_untouched(self):
        r = Redactor()
        r.add('hunter2hunter2', sure=True)
        ev = {'event': 'said', 'text': 'pw hunter2hunter2', 'outcome': {'raw': ['hunter2hunter2']}}
        out = r.event(ev)
        self.assertEqual(out['text'], f'pw {MASK}')
        self.assertEqual(out['outcome']['raw'], [MASK])
        self.assertEqual(ev['text'], 'pw hunter2hunter2')


class ObviousSecretsTest(unittest.TestCase):
    def test_a_key_assignment_is_masked_without_knowing_the_value(self):
        r = Redactor()
        for line, name in (
            ('export OPENAI_API_KEY=sk-123456', 'OPENAI_API_KEY'),
            ('GITHUB_TOKEN="ghp_abcdef"', 'GITHUB_TOKEN'),
            ('db_password: hunter22', 'db_password'),
            ('SECRET_KEY_BASE=deadbeef', 'SECRET_KEY_BASE'),
            ('DATABASE_URL=postgres://u:p@h/db', 'DATABASE_URL'),
        ):
            masked = r.text(line)
            self.assertIn(name, masked)
            self.assertIn(MASK, masked, line)
            for leak in ('sk-123456', 'ghp_abcdef', 'hunter22', 'deadbeef', 'u:p@h'):
                self.assertNotIn(leak, masked)

    def test_a_url_password_is_masked(self):
        self.assertEqual(
            Redactor().text('use postgres://app:pa55word@db:5432/app'),
            f'use postgres://app:{MASK}@db:5432/app',
        )

    def test_ordinary_settings_are_left_alone(self):
        for line in ('PORT=3000', 'monkey=1', 'NODE_ENV=development', 'keyboard: us'):
            self.assertEqual(Redactor().text(line), line)

    def test_a_connection_string_without_credentials_is_not_a_secret(self):
        # Run 4: the saved SETUP.md said `DATABASE_URL=••••` for the repo's own
        # `file:./data.db?connection_limit=1`, and its `cat > .env` step could not be run.
        r = Redactor()
        r.seed({'DATABASE_URL': 'file:./data.db?connection_limit=1'})
        line = 'DATABASE_URL=file:./data.db?connection_limit=1 and redis://localhost:6379'
        self.assertEqual(r.text(line), line)

    def test_a_connection_string_with_a_password_masks_only_the_password(self):
        r = Redactor()
        r.seed({'DATABASE_URL': 'postgres://app:pa55word@db:5432/app'})
        self.assertEqual(
            r.text('DATABASE_URL=postgres://app:pa55word@db:5432/app'),
            f'DATABASE_URL=postgres://app:{MASK}@db:5432/app',
        )

    def test_a_masked_value_keeps_its_closing_backtick(self):
        self.assertEqual(
            Redactor().text('`SESSION_SECRET=abc123def` as a placeholder'),
            f'`SESSION_SECRET={MASK}` as a placeholder',
        )


class PersonsOwnWordsTest(unittest.TestCase):
    """Their echo goes out the moment they send it, before anything saved the value."""

    def test_a_secret_said_in_words_is_masked_in_their_echo(self):
        for said, leak in (
            ('the database password is correct-horse-9', 'correct-horse-9'),
            ('my api key: sk-live-123', 'sk-live-123'),
            ('token is "abc123xyz"', 'abc123xyz'),
        ):
            out = Redactor().event({'event': 'you_said', 'text': said})['text']
            self.assertNotIn(leak, out, said)
            self.assertIn(MASK, out)

    def test_the_transcript_entry_is_masked_the_same_way(self):
        out = Redactor().event({'kind': 'you', 'text': 'password is hunter22'})
        self.assertEqual(out['text'], f'password is {MASK}')

    def test_the_agents_own_prose_is_not_second_guessed(self):
        said = {'event': 'said', 'text': 'The password is required to connect.'}
        self.assertEqual(Redactor().event(said), said)


class ScrubTest(unittest.TestCase):
    def test_a_transcript_is_rewritten_in_place_after_a_save(self):
        transcript = [{'kind': 'you', 'text': 'the db password is pl4intext!'}]
        r = Redactor()
        r.add('pl4intext!', sure=True)
        r.scrub(transcript)
        self.assertEqual(transcript[0]['text'], f'the db password is {MASK}')


if __name__ == '__main__':
    unittest.main()


class LiftTest(unittest.TestCase):
    """A credential typed into a message is taken out BEFORE the message is kept anywhere: the
    value goes to the project's secrets, the message keeps its name and a mask."""

    def test_a_named_credential_is_lifted_and_masked(self):
        from setup_core.redact import MASK, lift

        text, found = lift(
            'Use this redis credential: REDIS_URL=redis://:Rk44openerSecret@localhost:6379 '
            'and ADMIN_TOKEN=Tk55idleSecretZ please'
        )
        self.assertEqual(
            found,
            {
                'REDIS_URL': 'redis://:Rk44openerSecret@localhost:6379',
                'ADMIN_TOKEN': 'Tk55idleSecretZ',
            },
        )
        self.assertNotIn('Rk44openerSecret', text)
        self.assertNotIn('Tk55idleSecretZ', text)
        self.assertIn(f'REDIS_URL={MASK}', text)
        self.assertIn(f'ADMIN_TOKEN={MASK}', text)

    def test_a_bare_url_with_a_password_is_named_by_its_scheme(self):
        from setup_core.redact import lift

        text, found = lift('the db is postgres://app:Pw7cloudSecret@db.internal:5432/app ok')
        self.assertEqual(
            found, {'DATABASE_URL': 'postgres://app:Pw7cloudSecret@db.internal:5432/app'}
        )
        self.assertNotIn('Pw7cloudSecret', text)

    def test_a_password_said_in_words_is_lifted(self):
        from setup_core.redact import lift

        text, found = lift('the admin password is hunter22, use port 4000')
        self.assertEqual(found, {'PASSWORD': 'hunter22'})
        self.assertNotIn('hunter22', text)
        self.assertIn('port 4000', text)

    def test_ordinary_words_and_settings_are_left_alone(self):
        from setup_core.redact import lift

        for said in (
            'use port 4000 and fake the database',
            'PORT=3000 NODE_ENV=development',
            'the key is to use sqlite',
            'docs at https://example.com/setup',
        ):
            with self.subTest(said=said):
                self.assertEqual(lift(said), (said, {}))


class WhatSetupMaySaveTest(unittest.TestCase):
    """A saved secret is in the environment of every later command, outside the cage too. So
    setup never saves a name that changes what a command RUNS, and never quietly replaces one
    the project already has: that goes through the secret card, which the person answers."""

    def test_a_name_that_changes_what_runs_is_refused(self):
        from setup_core.redact import unsafe_name

        for name in (
            'NODE_OPTIONS',
            'GIT_SSH_COMMAND',
            'PATH',
            'LD_PRELOAD',
            'DYLD_INSERT_LIBRARIES',
            'PYTHONPATH',
            'PYTHONSTARTUP',
            'npm_config_script_shell',
            'BASH_ENV',
            'ENV',
            'VARIC_HOST_TOKEN',
        ):
            with self.subTest(name=name):
                self.assertTrue(unsafe_name(name))

    def test_an_ordinary_secret_name_is_fine(self):
        from setup_core.redact import unsafe_name

        for name in ('DATABASE_URL', 'STRIPE_KEY', 'GITHUB_TOKEN', 'REDIS_URL', 'PASSWORD'):
            with self.subTest(name=name):
                self.assertEqual(unsafe_name(name), '')

    def test_a_name_that_picks_the_runtime_is_refused(self):
        """R743: Varic puts the declared runtimes on the PATH; a saved GOTOOLCHAIN, JAVA_HOME or
        MISE_* would hand every later command another one."""
        from setup_core.redact import _UNSAFE, unsafe_name

        names = [
            'GOROOT', 'GOTOOLCHAIN', 'GOFLAGS', 'GOENV', 'GOSUMDB', 'GONOSUMDB', 'GONOSUMCHECK',
            'GOINSECURE', 'JAVA_HOME', 'JDK_HOME', 'JRE_HOME', 'MAVEN_OPTS', 'MAVEN_ARGS',
            'M2_HOME', 'MAVEN_HOME', 'GRADLE_OPTS', 'GRADLE_USER_HOME', 'CARGO_HOME', 'RUSTC',
            'RUSTC_WRAPPER', 'RUSTC_WORKSPACE_WRAPPER', 'RUSTFLAGS', 'RUSTDOCFLAGS', 'GEM_HOME',
            'GEM_PATH', 'BUNDLE_GEMFILE', 'BUNDLE_PATH', 'BUNDLE_BIN', 'BUNDLE_APP_CONFIG',
            'NVM_DIR', 'N_PREFIX', 'VOLTA_HOME', 'FNM_DIR', 'COREPACK_HOME', 'VIRTUAL_ENV',
            'UV_PYTHON', 'UV_PYTHON_INSTALL_DIR', 'UV_PYTHON_DOWNLOADS',
            'MISE_DATA_DIR', 'RTX_DATA_DIR', 'ASDF_DIR', 'RUSTUP_HOME', 'CARGO_BUILD_RUSTC',
            'CARGO_TARGET_X86_64_UNKNOWN_LINUX_GNU_RUNNER', 'RBENV_ROOT', 'PYENV_ROOT',
            'JENV_ROOT', 'SDKMAN_DIR', 'RUBY_BUILD_MIRROR_URL', 'RUBY_CONFIGURE_OPTS',
            'mise_env',
        ]  # fmt: skip
        for name in names:
            with self.subTest(name=name):
                self.assertTrue(unsafe_name(name))
        self.assertTrue(set(names[:38]) <= _UNSAFE)

    def test_a_private_registry_name_is_still_saved(self):
        from setup_core.redact import unsafe_name

        for name in (
            'GOPROXY', 'GOPRIVATE', 'BUNDLE_GEMS__EXAMPLE__COM', 'BUNDLE_RUBYGEMS__PKG__GITHUB__COM',
            'PIP_INDEX_URL', 'PIP_EXTRA_INDEX_URL', 'UV_INDEX_URL', 'UV_INDEX', 'NODE_EXTRA_CA_CERTS',
        ):  # fmt: skip
            with self.subTest(name=name):
                self.assertEqual(unsafe_name(name), '')

    def test_a_typed_value_never_replaces_one_the_project_has(self):
        from setup_core.redact import split_lifted

        save, kept = split_lifted(
            {
                'DATABASE_URL': 'postgres://u:new@h/db',
                'REDIS_URL': 'redis://:x9@h',
                'LD_PRELOAD': 'x.so',
            },
            {'DATABASE_URL': 'postgres://u:old@h/db', 'REDIS_URL': 'redis://:x9@h'},
        )
        self.assertEqual(save, {'REDIS_URL': 'redis://:x9@h'})
        self.assertEqual(kept, ['DATABASE_URL'])
