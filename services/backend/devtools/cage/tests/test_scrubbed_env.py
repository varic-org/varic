"""Scrubbed-env security tests (docs/CAGE_DESIGN.md §2.4, §5, §7 last bullet).

The crown-jewel test: even with EVERY secret set in os.environ, the constructed cage
env leaks none of them. This is the token-boundary regression guard — any future change
that filters os.environ instead of constructing a whitelist fails here.
"""

import os
from unittest import mock

from django.test import SimpleTestCase

from ..scrubbed_env import (
    CAGE_PORT,
    CAGE_PROXY_DEFAULT,
    DEFAULT_PATH,
    FORBIDDEN_KEYS,
    PLAYWRIGHT_CACHE_DEFAULT,
    PREWARM_NODE_GYP_DIR,
    RESERVED_PREFIXES,
    _valid_env_name,
    build_scrubbed_env,
    user_env_rejection,
)

_EXPECTED_KEYS = {
    'PATH',
    'HOME',
    'TMPDIR',
    'LANG',
    'LC_ALL',
    'NODE_ENV',
    'BROWSER',
    'PORT',
    'CI',
    'VARIC_UX_PREVIEW',
    'PLAYWRIGHT_BROWSERS_PATH',
    'NPM_CONFIG_CACHE',
    'NPM_CONFIG_UPDATE_NOTIFIER',
    'NPM_CONFIG_FUND',
    'NPM_CONFIG_AUDIT',
    'COREPACK_HOME',
    'COREPACK_ENABLE_DOWNLOAD_PROMPT',
    # PR3 §3.2 tier-1 pre-warm pointers (ESBUILD_BINARY_PATH deliberately absent — see below)
    'PLAYWRIGHT_SKIP_BROWSER_DOWNLOAD',
    'npm_config_devdir',
    # PR3 §3.1 proxy hint layer
    'HTTP_PROXY',
    'HTTPS_PROXY',
    'NPM_CONFIG_PROXY',
    'NPM_CONFIG_HTTPS_PROXY',
    'NO_PROXY',
    # User-overridable DEFAULT (not a control var — excluded from CONTROL_NAMES):
    # turbo 2 strict mode would strip the injected PORT (preview-boot-resilience).
    'TURBO_ENV_MODE',
}


class ScrubbedEnvSecurityTest(SimpleTestCase):
    def test_no_secret_leaks_even_when_set_in_os_environ(self):
        """Set every forbidden key (plus a booby-trapped POSTGRES_PASSWORD value) in
        os.environ; assert NONE appear as a key OR as a value in the scrubbed env."""
        poison = {k: f'SECRET-{k}' for k in FORBIDDEN_KEYS}
        poison['ANTHROPIC_API_KEY'] = 'sk-ant-should-never-appear'
        with mock.patch.dict(os.environ, poison, clear=False):
            env = build_scrubbed_env(None)
        for forbidden in FORBIDDEN_KEYS:
            self.assertNotIn(forbidden, env, f'{forbidden} leaked as a key')
        leaked_values = [v for v in poison.values()]
        for v in env.values():
            for secret in leaked_values:
                self.assertNotIn(secret, v, f'a secret value leaked into {v!r}')

    def test_exact_whitelist_keyset(self):
        self.assertEqual(set(build_scrubbed_env(None)), _EXPECTED_KEYS)

    def test_path_is_container_constant_not_host(self):
        """PATH must be the deterministic container path even if the host PATH is exotic."""
        with mock.patch.dict(os.environ, {'PATH': '/host/only/nvm/bin'}, clear=False):
            env = build_scrubbed_env(None)
        self.assertEqual(env['PATH'], DEFAULT_PATH)

    def test_deterministic_values(self):
        env = build_scrubbed_env(None)
        self.assertEqual(env['PORT'], str(CAGE_PORT))
        self.assertEqual(env['NODE_ENV'], 'development')
        self.assertEqual(env['BROWSER'], 'none')
        self.assertEqual(env['CI'], '1')
        self.assertEqual(env['VARIC_UX_PREVIEW'], '1')
        self.assertEqual(env['PLAYWRIGHT_BROWSERS_PATH'], PLAYWRIGHT_CACHE_DEFAULT)

    def test_playwright_cache_override(self):
        with mock.patch.dict(os.environ, {'PLAYWRIGHT_BROWSERS_PATH': '/mnt/prewarm'}, clear=False):
            env = build_scrubbed_env(None)
        self.assertEqual(env['PLAYWRIGHT_BROWSERS_PATH'], '/mnt/prewarm')

    def test_no_npm_registry_hint(self):
        """NPM_CONFIG_REGISTRY is deliberately unset — enforcement is the netns (PR3)."""
        self.assertNotIn('NPM_CONFIG_REGISTRY', build_scrubbed_env(None))

    def test_home_is_on_the_writable_work_volume(self):
        """M3: HOME must be writable (rootfs is read-only; only /tmp,/work,/out are writable),
        else JS toolchains EROFS and the boot is mis-blamed on the repo."""
        self.assertTrue(build_scrubbed_env(None)['HOME'].startswith('/work'))

    # ── PR3 §3.2 tier-1 pre-warm pointers ──
    def test_prewarm_env_points_at_baked_caches(self):
        env = build_scrubbed_env(None)
        self.assertEqual(env['npm_config_devdir'], PREWARM_NODE_GYP_DIR)
        self.assertEqual(env['PLAYWRIGHT_SKIP_BROWSER_DOWNLOAD'], '1')
        self.assertTrue(env['npm_config_devdir'].startswith('/opt/varic-cache'))

    def test_esbuild_binary_path_is_never_exported(self):
        """LIVE-FOUND (2026-07-25, §4.2 gate check 7): esbuild's install script validates the
        binary at ESBUILD_BINARY_PATH against the version the repo resolved and FAILS the
        install on a mismatch — one baked binary cannot satisfy arbitrary repos, so exporting
        it turned every vite repo into install_failed. esbuild downloads through the proxy."""
        self.assertNotIn('ESBUILD_BINARY_PATH', build_scrubbed_env(None))

    # ── PR3 §3.1 proxy hint layer ──
    def test_proxy_hint_points_at_the_allowlist_proxy(self):
        env = build_scrubbed_env(None)
        self.assertEqual(env['HTTP_PROXY'], CAGE_PROXY_DEFAULT)
        self.assertEqual(env['HTTPS_PROXY'], CAGE_PROXY_DEFAULT)
        self.assertEqual(env['NPM_CONFIG_PROXY'], CAGE_PROXY_DEFAULT)
        self.assertEqual(env['NPM_CONFIG_HTTPS_PROXY'], CAGE_PROXY_DEFAULT)

    def test_proxy_url_override(self):
        with mock.patch.dict(os.environ, {'VARIC_CAGE_PROXY_URL': 'http://10.0.0.5:9999'}):
            env = build_scrubbed_env(None)
        self.assertEqual(env['HTTP_PROXY'], 'http://10.0.0.5:9999')
        self.assertEqual(env['NPM_CONFIG_HTTPS_PROXY'], 'http://10.0.0.5:9999')

    def test_no_proxy_exempts_localhost(self):
        """Phase-2 localhost capture (and any localhost install step) must bypass the proxy."""
        no_proxy = build_scrubbed_env(None)['NO_PROXY']
        self.assertIn('localhost', no_proxy)
        self.assertIn('127.0.0.1', no_proxy)

    def test_proxy_url_is_not_a_secret_leak(self):
        """The proxy URL is a non-secret ops pointer; setting secrets must still not leak."""
        env = build_scrubbed_env(None)
        for v in env.values():
            self.assertNotIn('sk-ant', v)


class _FakeCred:
    def __init__(self, app_env):
        self.app_env = app_env


class _FakeProject:
    """Duck-typed stand-in for a Django Project with a reverse `credential` (no DB)."""

    def __init__(self, app_env=None):
        self.credential = _FakeCred(app_env) if app_env is not None else None


class ScrubbedEnvUserLayerTest(SimpleTestCase):
    """The per-project app-env merge: user vars reach the boot but can NEVER clobber a
    control var or reintroduce a forbidden secret key (control spread wins)."""

    def test_valid_app_var_is_present(self):
        env = build_scrubbed_env(_FakeProject({'DATABASE_URL': 'postgres://x', 'MY_FLAG': '1'}))
        self.assertEqual(env['DATABASE_URL'], 'postgres://x')
        self.assertEqual(env['MY_FLAG'], '1')

    def test_forbidden_key_is_stripped(self):
        env = build_scrubbed_env(_FakeProject({'ANTHROPIC_API_KEY': 'sk-ant-evil'}))
        self.assertNotIn('ANTHROPIC_API_KEY', env)
        for v in env.values():
            self.assertNotIn('sk-ant-evil', v)

    def test_forbidden_postgres_key_is_stripped(self):
        env = build_scrubbed_env(_FakeProject({'POSTGRES_PASSWORD': 'pwn'}))
        self.assertNotIn('POSTGRES_PASSWORD', env)
        for v in env.values():
            self.assertNotIn('pwn', v)

    def test_control_var_cannot_be_clobbered(self):
        """A user var named like a control var must NOT overwrite the control value."""
        hostile = {
            'PORT': '9999',
            'NODE_ENV': 'production',
            'PATH': '/evil',
            'HTTP_PROXY': 'http://evil',
        }
        env = build_scrubbed_env(_FakeProject(hostile))
        self.assertEqual(env['PORT'], str(CAGE_PORT))
        self.assertEqual(env['NODE_ENV'], 'development')
        self.assertEqual(env['PATH'], DEFAULT_PATH)
        self.assertEqual(env['HTTP_PROXY'], CAGE_PROXY_DEFAULT)

    def test_malformed_keys_rejected(self):
        env = build_scrubbed_env(
            _FakeProject(
                {
                    'BAD KEY': 'x',
                    '=x': 'y',
                    '': 'z',
                    '1LEADING': 'n',
                    'has=eq': 'q',
                    'TRAIL_NL\n': 't',
                    'GOOD_ONE': 'ok',
                }
            )
        )
        for bad in ('BAD KEY', '=x', '', '1LEADING', 'has=eq', 'TRAIL_NL\n'):
            self.assertNotIn(bad, env)
        self.assertEqual(env['GOOD_ONE'], 'ok')

    def test_reserved_prefix_keys_stripped(self):
        """A direct caller can't smuggle NPM_CONFIG_/PLAYWRIGHT_/VARIC_ names into the app."""
        env = build_scrubbed_env(
            _FakeProject(
                {
                    'NPM_CONFIG_REGISTRY': 'http://evil',
                    'PLAYWRIGHT_BROWSERS_PATH': '/evil',
                    'VARIC_FOO': 'x',
                    'GOOD_ONE': 'ok',
                }
            )
        )
        for bad in ('NPM_CONFIG_REGISTRY', 'VARIC_FOO'):
            self.assertNotIn(bad, env)
        # PLAYWRIGHT_BROWSERS_PATH is a control key too — must keep the control value.
        self.assertEqual(env['PLAYWRIGHT_BROWSERS_PATH'], PLAYWRIGHT_CACHE_DEFAULT)
        self.assertEqual(env['GOOD_ONE'], 'ok')

    def test_user_env_rejection_non_vacuous(self):
        self.assertIsNone(user_env_rejection('DATABASE_URL'))
        self.assertIsNotNone(user_env_rejection('ANTHROPIC_API_KEY'))  # forbidden
        self.assertIsNotNone(user_env_rejection('POSTGRES_PASSWORD'))  # forbidden
        self.assertIsNotNone(user_env_rejection('NPM_CONFIG_REGISTRY'))  # reserved prefix
        self.assertIsNotNone(user_env_rejection('VARIC_ANYTHING'))  # reserved prefix
        self.assertIsNotNone(user_env_rejection('BAD KEY'))  # malformed
        self.assertIsNotNone(user_env_rejection('TRAIL\n'))  # trailing newline
        for p in RESERVED_PREFIXES:
            self.assertIsNotNone(user_env_rejection(p + 'X'))

    def test_none_project_is_byte_identical(self):
        """The user layer must NOT change the no-project env at all (keyset + values)."""
        self.assertEqual(build_scrubbed_env(None), build_scrubbed_env(_FakeProject(None)))
        self.assertEqual(set(build_scrubbed_env(None)), _EXPECTED_KEYS)

    def test_empty_app_env_is_byte_identical(self):
        self.assertEqual(build_scrubbed_env(_FakeProject({})), build_scrubbed_env(None))

    def test_valid_env_name(self):
        for ok in ('A', '_x', 'DATABASE_URL', 'my_flag_2'):
            self.assertTrue(_valid_env_name(ok))
        for bad in ('', '1a', 'a b', 'a=b', 'a\x00b', 'a-b', 'FOO\n', 'PATH\n', None, 5):
            self.assertFalse(_valid_env_name(bad))

    def test_turbo_env_mode_defaults_loose_user_wins(self):
        """Preview-boot resilience: TURBO_ENV_MODE=loose by default (turbo 2 strict mode
        strips the injected PORT) — but it is a DEFAULT, not a control var: a user value
        wins and the name is writable (excluded from CONTROL_NAMES)."""
        from ..scrubbed_env import CONTROL_NAMES

        self.assertEqual(build_scrubbed_env(None)['TURBO_ENV_MODE'], 'loose')
        env = build_scrubbed_env(_FakeProject({'TURBO_ENV_MODE': 'strict'}))
        self.assertEqual(env['TURBO_ENV_MODE'], 'strict')
        self.assertNotIn('TURBO_ENV_MODE', CONTROL_NAMES)
        self.assertIsNone(user_env_rejection('TURBO_ENV_MODE'))

    def test_user_values_are_quote_normalized_defensively(self):
        """Legacy rows stored before write-time stripping may carry a matching quote
        pair — the merge re-normalizes (one MATCHING pair only, dotenv semantics)."""
        env = build_scrubbed_env(
            _FakeProject(
                {
                    'API_URL': '"http://api"',
                    'TOKEN': "'t0k'",
                    'ODD': '"unmatched',
                }
            )
        )
        self.assertEqual(env['API_URL'], 'http://api')
        self.assertEqual(env['TOKEN'], 't0k')
        self.assertEqual(env['ODD'], '"unmatched')
