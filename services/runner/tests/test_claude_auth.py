"""Unit tests for runner.apply_claude_auth / _have_claude_auth (M7 Phase 5a).

apply_claude_auth centralizes the Claude-credential injection for the 3 `claude -p`
child-env sites (auditor scan, _implement_batch worker, _run_cell). It must:
  - subscription → set CLAUDE_CODE_OAUTH_TOKEN, ensure ANTHROPIC_API_KEY is ABSENT
    (the api key takes precedence if both are set);
  - api_key (default; v1 control planes that send no auth_mode) → set ANTHROPIC_API_KEY,
    never the OAuth var;
  - neither → set neither.

No network. Run: python runner/tests/test_claude_auth.py
"""

import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
try:
    import main as rm  # when run from runner/
except ImportError:
    from runner import main as rm

OAUTH = 'CLAUDE_CODE_OAUTH_TOKEN'
APIKEY = 'ANTHROPIC_API_KEY'


class ApplyClaudeAuthTest(unittest.TestCase):
    # ── subscription: only the OAuth var, never the api key ───────────────────
    def test_subscription_sets_only_oauth_token(self):
        env = {}
        rm.apply_claude_auth(env, {'auth_mode': 'subscription', 'oauth_token': 'sk-ant-oat01-TOK'})
        self.assertEqual(env.get(OAUTH), 'sk-ant-oat01-TOK')
        self.assertNotIn(APIKEY, env)

    def test_subscription_pops_preexisting_api_key(self):
        # The api key takes precedence if both are set, so it MUST be removed.
        env = {APIKEY: 'sk-ant-LEFTOVER'}
        rm.apply_claude_auth(env, {'auth_mode': 'subscription', 'oauth_token': 'sk-ant-oat01-TOK'})
        self.assertEqual(env.get(OAUTH), 'sk-ant-oat01-TOK')
        self.assertNotIn(APIKEY, env)

    def test_stray_oauth_token_ignored_in_api_key_mode(self):
        # auth_mode is STRICTLY authoritative: no auth_mode ⟹ api_key, so a stray
        # oauth_token is IGNORED (not promoted to subscription).
        env = {}
        rm.apply_claude_auth(
            env, {'oauth_token': 'sk-ant-oat01-TOK', 'anthropic_key': 'sk-ant-KEY'}
        )
        self.assertEqual(env.get(APIKEY), 'sk-ant-KEY')
        self.assertNotIn(OAUTH, env)

    def test_stray_api_key_ignored_in_subscription_mode(self):
        # In subscription mode a stray anthropic_key is IGNORED; the token is used.
        env = {}
        rm.apply_claude_auth(
            env,
            {
                'auth_mode': 'subscription',
                'oauth_token': 'sk-ant-oat01-TOK',
                'anthropic_key': 'sk-ant-STRAY',
            },
        )
        self.assertEqual(env.get(OAUTH), 'sk-ant-oat01-TOK')
        self.assertNotIn(APIKEY, env)

    def test_subscription_mode_but_no_token_pops_api_key_sets_no_oauth(self):
        # Misconfigured subscription (mode set, token missing): never fall back to
        # the api key — pop it; leave OAuth unset (the "needs token" state).
        env = {APIKEY: 'sk-ant-OLD'}
        rm.apply_claude_auth(env, {'auth_mode': 'subscription'})
        self.assertNotIn(APIKEY, env)
        self.assertNotIn(OAUTH, env)

    # ── api_key (default / v1): only the api key, never the OAuth var ──────────
    def test_api_key_sets_only_anthropic_api_key(self):
        env = {}
        rm.apply_claude_auth(env, {'auth_mode': 'api_key', 'anthropic_key': 'sk-ant-KEY'})
        self.assertEqual(env.get(APIKEY), 'sk-ant-KEY')
        self.assertNotIn(OAUTH, env)

    def test_missing_auth_mode_defaults_to_api_key(self):
        # v1 control plane sends no auth_mode → unchanged api_key behavior.
        env = {}
        rm.apply_claude_auth(env, {'anthropic_key': 'sk-ant-KEY'})
        self.assertEqual(env.get(APIKEY), 'sk-ant-KEY')
        self.assertNotIn(OAUTH, env)

    # ── neither present → neither var set ─────────────────────────────────────
    def test_neither_sets_nothing(self):
        env = {}
        rm.apply_claude_auth(env, {'auth_mode': 'api_key'})
        self.assertNotIn(APIKEY, env)
        self.assertNotIn(OAUTH, env)

    def test_none_creds_sets_nothing(self):
        env = {}
        rm.apply_claude_auth(env, None)
        self.assertNotIn(APIKEY, env)
        self.assertNotIn(OAUTH, env)

    def test_returns_same_env_mutated_in_place(self):
        env = {'X': '1'}
        out = rm.apply_claude_auth(env, {'anthropic_key': 'sk-ant-KEY'})
        self.assertIs(out, env)
        self.assertEqual(env['X'], '1')  # unrelated keys untouched


class HaveClaudeAuthTest(unittest.TestCase):
    def test_subscription_with_token_ready(self):
        self.assertTrue(rm._have_claude_auth({'auth_mode': 'subscription', 'oauth_token': 'T'}))

    def test_subscription_without_token_not_ready(self):
        self.assertFalse(rm._have_claude_auth({'auth_mode': 'subscription'}))

    def test_api_key_present_ready(self):
        self.assertTrue(rm._have_claude_auth({'anthropic_key': 'K'}))

    def test_api_key_absent_not_ready(self):
        self.assertFalse(rm._have_claude_auth({'auth_mode': 'api_key'}))

    def test_stray_oauth_token_does_not_make_api_key_ready(self):
        # api_key mode + a stray oauth_token but no key → NOT ready.
        self.assertFalse(rm._have_claude_auth({'oauth_token': 'T'}))

    def test_empty_not_ready(self):
        self.assertFalse(rm._have_claude_auth({}))


class BareModeFlagTest(unittest.TestCase):
    """Slice 2 (QM_SLICE_2_AUTH_AND_JAIL.md): --bare never reads OAuth/keychain creds,
    so it is only safe when the EFFECTIVE child env carries an API key."""

    def test_api_key_env_gets_bare(self):
        self.assertEqual(rm.bare_mode_flag({APIKEY: 'sk-ant-KEY'}), '--bare')

    def test_oauth_only_env_gets_safe_mode(self):
        self.assertEqual(rm.bare_mode_flag({OAUTH: 'sk-ant-oat01-TOK'}), '--safe-mode')

    def test_ambient_env_gets_safe_mode(self):
        # Neither var ⟹ ambient (keychain) auth ⟹ --bare would be "Not logged in".
        self.assertEqual(rm.bare_mode_flag({}), '--safe-mode')

    def test_both_set_prefers_bare(self):
        # Mirrors claude's own precedence: an API key wins when both are set.
        self.assertEqual(rm.bare_mode_flag({APIKEY: 'K', OAUTH: 'T'}), '--bare')

    def test_empty_string_key_is_not_auth(self):
        self.assertEqual(rm.bare_mode_flag({APIKEY: ''}), '--safe-mode')


class ClaudeChildEnvTest(unittest.TestCase):
    """The fast-path env jail: built from EMPTY, allowlist passthrough only —
    but ONLY when an explicit credential rides the env. Ambient-keychain auth
    does not survive a jailed HOME (live-verified 2026-08-05 on 2.1.185), so an
    ambient env inherits the real HOME and the flag carries the config cut."""

    def test_home_and_config_dir_point_into_jail(self):
        env = rm.claude_child_env({APIKEY: 'sk-ant-KEY'}, '/tmp/jail-x')
        self.assertEqual(env['HOME'], '/tmp/jail-x')
        self.assertEqual(env['CLAUDE_CONFIG_DIR'], os.path.join('/tmp/jail-x', '.claude'))

    def test_ambient_env_is_not_jailed(self):
        # No explicit credential ⟹ keychain auth ⟹ the jail would break it
        # (verified live: jailed --safe-mode → "Not logged in"). Full inherit,
        # terminal knobs added, HOME untouched.
        source = {'HOME': '/Users/real', 'PATH': '/usr/bin', 'RANDOM_VAR': 'kept'}
        os.environ['VARIC_ALLOW_AMBIENT_AUTH'] = '1'  # ambient is opt-in now
        try:
            env = rm.claude_child_env(source, '/tmp/jail-x')
        finally:
            os.environ.pop('VARIC_ALLOW_AMBIENT_AUTH', None)
        self.assertEqual(env['HOME'], '/Users/real')
        self.assertEqual(env['RANDOM_VAR'], 'kept')
        self.assertEqual(env['NO_COLOR'], '1')
        self.assertNotIn('CLAUDE_CONFIG_DIR', env)

    def test_oauth_token_env_is_jailed(self):
        env = rm.claude_child_env({OAUTH: 'T', 'HOME': '/Users/real'}, '/tmp/jail-z')
        self.assertEqual(env['HOME'], '/tmp/jail-z')
        self.assertEqual(env.get(OAUTH), 'T')

    def test_only_allowlisted_vars_pass_through(self):
        source = {
            'PATH': '/usr/bin',
            APIKEY: 'sk-ant-KEY',
            'HOME': '/Users/real',  # must be overridden by the jail
            'AWS_SECRET_ACCESS_KEY': 'leak-me',  # must be cut
            'DEVTOOLS_URL': 'http://x',  # not a fast-path var — cut
            'SHELL': '/bin/zsh',  # cut
        }
        env = rm.claude_child_env(source, '/tmp/jail-y')
        self.assertEqual(env['PATH'], '/usr/bin')
        self.assertEqual(env[APIKEY], 'sk-ant-KEY')
        self.assertEqual(env['HOME'], '/tmp/jail-y')  # jail wins over source HOME
        self.assertNotIn('AWS_SECRET_ACCESS_KEY', env)
        self.assertNotIn('DEVTOOLS_URL', env)
        self.assertNotIn('SHELL', env)

    def test_exact_contents_no_surprises(self):
        # The jail is an ALLOWLIST: assert the complete key set so a future
        # accidental widening fails a test instead of shipping silently.
        env = rm.claude_child_env({'PATH': '/usr/bin', OAUTH: 'T'}, '/tmp/j')
        self.assertEqual(set(env), {'HOME', 'CLAUDE_CONFIG_DIR', 'NO_COLOR', 'TERM', 'PATH', OAUTH})
        self.assertEqual(env['NO_COLOR'], '1')
        self.assertEqual(env['TERM'], 'dumb')

    def test_per_run_credential_reaches_the_flag_decision(self):
        """The desktop/local shape: the credential lives in the caller's
        extra_env, NOT os.environ. _run_fast_path merges them before deciding,
        so an env-less process still picks the right flag and passes the token
        through — the hole R82 would otherwise leave off the cloud box."""
        os_environ_like = {'PATH': '/usr/bin'}  # no credential here
        extra_env = {}
        rm.apply_claude_auth(
            extra_env, {'auth_mode': 'subscription', 'oauth_token': 'sk-ant-oat01-SEALED'}
        )
        merged = {**os_environ_like, **extra_env}
        env = rm.claude_child_env(merged, '/tmp/j3')
        self.assertEqual(env.get(OAUTH), 'sk-ant-oat01-SEALED')
        self.assertEqual(env['HOME'], '/tmp/j3')  # explicit cred ⟹ jailed
        self.assertEqual(rm.bare_mode_flag(env), '--safe-mode')
        # Without the merge the decision is made blind: no credential reaches the
        # child, and it is NOT jailed (the ambient branch inherits as-is).
        os.environ['VARIC_ALLOW_AMBIENT_AUTH'] = '1'  # ambient is opt-in now
        try:
            blind = rm.claude_child_env(os_environ_like, '/tmp/j3')
        finally:
            os.environ.pop('VARIC_ALLOW_AMBIENT_AUTH', None)
        self.assertNotIn(OAUTH, blind)
        self.assertNotIn('CLAUDE_CONFIG_DIR', blind)

    def test_fast_path_signature_accepts_extra_env(self):
        import inspect

        params = inspect.signature(rm._run_fast_path).parameters
        self.assertIn('extra_env', params)
        self.assertIsNone(params['extra_env'].default)

    def test_auth_vars_ride_the_passthrough(self):
        # apply_claude_auth upstream → os.environ → jail keeps exactly those vars.
        source = {}
        rm.apply_claude_auth(source, {'auth_mode': 'subscription', 'oauth_token': 'T'})
        env = rm.claude_child_env(source, '/tmp/j2')
        self.assertEqual(env.get(OAUTH), 'T')
        self.assertNotIn(APIKEY, env)
        # And the flag decision on that env is the subscription-safe one.
        self.assertEqual(rm.bare_mode_flag(env), '--safe-mode')


class NoCredentialIsARefusalTest(unittest.TestCase):
    """A project with no credential must NOT borrow the machine's login.

    This is the defect a real Codex-only project exposed: it had zero credentials,
    ran anyway on the developer's personal Claude session, and said nothing. On a
    customer's machine there is no ambient session, so the first honest signal
    would have arrived in production."""

    def tearDown(self):
        os.environ.pop('VARIC_ALLOW_AMBIENT_AUTH', None)

    def test_no_credential_raises_instead_of_borrowing(self):
        with self.assertRaises(rm.NoProjectCredential) as ctx:
            rm.claude_child_env({'PATH': '/usr/bin'}, '/tmp/jail-none')
        self.assertIn('connect one in the project', str(ctx.exception))

    def test_the_refusal_names_the_dev_escape_hatch(self):
        with self.assertRaises(rm.NoProjectCredential) as ctx:
            rm.claude_child_env({'PATH': '/usr/bin'}, '/tmp/jail-none')
        self.assertIn('VARIC_ALLOW_AMBIENT_AUTH', str(ctx.exception))

    def test_opt_in_restores_the_ambient_path(self):
        os.environ['VARIC_ALLOW_AMBIENT_AUTH'] = '1'
        env = rm.claude_child_env({'PATH': '/usr/bin'}, '/tmp/jail-none')
        self.assertNotIn('HOME', env)  # ambient = unjailed, as before

    def test_a_real_credential_never_needs_the_opt_in(self):
        env = rm.claude_child_env({'ANTHROPIC_API_KEY': 'sk-ant-x'}, '/tmp/jail-y')
        self.assertEqual(env['HOME'], '/tmp/jail-y')


if __name__ == '__main__':
    unittest.main()
