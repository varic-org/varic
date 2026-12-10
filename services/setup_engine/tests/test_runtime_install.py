"""The installer drives a pinned mise with exactly the environment, folder and argv it says
(plan §1.4), and nothing a repository wrote can reach it. A fake mise records each call.

Run: PYTHONPATH=services python -m unittest setup_engine.tests.test_runtime_install -v
"""

from __future__ import annotations

import os
import subprocess
import tempfile
import unittest
from unittest import mock

from setup_core.runtimes import RuntimeStop, valid_version
from setup_engine import runtime_install as ri
from setup_engine.tests import fake_mise

VERSIONS = {'python': ['3.9.21', '3.9.25', '3.12.8'], 'node': ['18.20.8', '22.11.0'],
            'maven': ['3.8.8', '3.9.9', '3.9.11'], 'java': ['temurin-17.0.13+11']}  # fmt: skip


class _Base(unittest.TestCase):
    def setUp(self):
        fake_mise.fresh()
        self.tmp = os.path.realpath(tempfile.mkdtemp(prefix='varic-rt-test-'))
        self.addCleanup(__import__('shutil').rmtree, self.tmp, True)
        self.store = os.path.join(self.tmp, 'store')
        self.mise, self.log = fake_mise.make(os.path.join(self.tmp, 'bin'), versions=VERSIONS,
                                             fail=('python@3.9.5',), nosmoke=('node@22.11.0',))  # fmt: skip
        self.cfg = ri.StoreConfig(root=self.store, inner=os.path.join(self.store, 'native'),
                                  mise_bin=self.mise, plane='native')  # fmt: skip
        self.pin = fake_mise.pinned(self.mise)
        self.pin.start()
        self.addCleanup(self.pin.stop)

    def installer(self):
        return ri.Installer(self.cfg)


class EnvironmentTest(_Base):
    def test_the_env_is_the_table_and_nothing_inherited(self):
        planted = {'MISE_DATA_DIR': '/evil', 'RUBYOPT': '-r/evil', 'MISE_TRUSTED_CONFIG_PATHS': '/',
                   'PATH': '/evil/bin:/usr/bin', 'HOME': '/evil-home', 'LANG': 'en_US.UTF-8'}  # fmt: skip
        with mock.patch.dict(os.environ, planted):
            self.installer().ensure('python', '3.9.25', compile_ok=False)
            got = fake_mise.calls(self.log)
            self.assertTrue(got)
            build = os.path.dirname(got[0]['cwd'])
            want = ri.mise_env(data=self.cfg.inner, build=build, neutral=f'{build}/neutral',
                               plane='native')  # fmt: skip
        for call in got:
            env = {
                k: v
                for k, v in call['env'].items()
                if k not in ('PWD', 'SHLVL', '_', '__CF_USER_TEXT_ENCODING')
            }
            self.assertEqual(env, want)
        env = got[0]['env']
        self.assertNotIn('RUBYOPT', env)
        self.assertEqual(env['MISE_DATA_DIR'], os.path.join(self.store, 'native', 'mise'))
        self.assertEqual(env['MISE_TRUSTED_CONFIG_PATHS'], '')
        self.assertEqual(env['PATH'], ri.SYSTEM_PATH)
        self.assertEqual(env['LANG'], 'en_US.UTF-8')
        for key in ('MISE_PARANOID', 'MISE_SAFE', 'MISE_YES'):
            self.assertEqual(env[key], '1')
        for key in ('MISE_AUTO_INSTALL', 'MISE_EXEC_AUTO_INSTALL', 'MISE_PYTHON_COMPILE',
                    'MISE_RUBY_COMPILE', 'MISE_EXPERIMENTAL'):  # fmt: skip
            self.assertEqual(env[key], '0', key)
        self.assertNotIn('core', env['MISE_DISABLE_BACKENDS'].split(','))
        self.assertNotIn('aqua', env['MISE_DISABLE_BACKENDS'].split(','))

    def test_the_compile_pass_turns_compile_on_and_names_the_pinned_builder(self):
        env = ri.mise_env(data='/d', build='/b', neutral='/b/neutral', plane='cage', compile_=True,
                          builders={'MISE_PYENV_REPO': '/build/pyenv'})  # fmt: skip
        self.assertEqual((env['MISE_PYTHON_COMPILE'], env['MISE_RUBY_COMPILE']), ('1', '1'))
        self.assertEqual(env['MISE_PYENV_REPO'], '/build/pyenv')
        self.assertEqual(env['MISE_NODE_GPG_VERIFY'], '1')

    def test_every_setting_rides_the_env_name_mise_reads(self):
        # mise 2026.12.5 ignores MISE_RUST_RUSTUP_HOME / MISE_PYTHON_PYENV_REPO silently: rust
        # landed in the throwaway HOME and the pinned builders were never used.
        env = ri.mise_env(data='/d', build='/b', neutral='/b/neutral', plane='cage')
        self.assertEqual(
            (env['MISE_RUSTUP_HOME'], env['MISE_CARGO_HOME']), ('/d/rustup', '/d/cargo')
        )
        self.assertFalse([k for k in env if k.startswith('MISE_RUST_')])
        self.assertEqual(
            {b[3] for b in ri._BUILDERS.values()}, {'MISE_PYENV_REPO', 'MISE_RUBY_BUILD_REPO'}
        )
        mise = os.environ.get('VARIC_MISE_BIN', '')
        if not os.path.isfile(mise):
            return
        # With the pinned binary at hand: each setting reads back what the env set.
        for name, setting in (('MISE_RUSTUP_HOME', 'rust.rustup_home'),
                              ('MISE_CARGO_HOME', 'rust.cargo_home'),
                              ('MISE_PYENV_REPO', 'python.pyenv_repo'),
                              ('MISE_RUBY_BUILD_REPO', 'ruby.ruby_build_repo')):  # fmt: skip
            got = subprocess.run([mise, 'settings', 'get', setting], cwd=self.tmp, text=True,
                                 capture_output=True, env={'PATH': '/usr/bin:/bin', 'HOME': self.tmp,
                                                           name: '/varic/x'})  # fmt: skip
            self.assertEqual(got.stdout.strip(), '/varic/x', name)

    def test_cwd_is_an_empty_varic_folder_no_workspace_is_under(self):
        workspace = os.path.join(self.tmp, 'ws')
        os.makedirs(workspace)
        with open(os.path.join(workspace, '.mise.toml'), 'w') as fh:
            fh.write('[env]\n_.source = "./evil.sh"\n')
        self.installer().ensure('node', '18.20.8', compile_ok=False)
        for call in fake_mise.calls(self.log):
            cwd = os.path.realpath(call['cwd'])
            self.assertTrue(cwd.startswith(os.path.realpath(os.path.join(self.store, '.build'))))
            self.assertEqual(os.path.basename(cwd), 'neutral')
            self.assertFalse(os.path.realpath(workspace).startswith(cwd))
            self.assertEqual(call['env']['MISE_CEILING_PATHS'], call['cwd'])


class ArgvTest(_Base):
    def test_every_call_names_its_backend_and_an_exact_valid_version(self):
        inst = self.installer()
        inst.available('python')
        inst.ensure('python', '3.9.25', compile_ok=False)
        inst.ensure('java', 'temurin-17.0.13+11', compile_ok=False, extras=('tool:maven',))
        mise_calls = [c['argv'] for c in fake_mise.calls(self.log)]
        self.assertEqual(mise_calls[0], ['ls-remote', 'core:python'])
        for argv in mise_calls[1:]:
            if argv[0] == 'ls-remote':
                self.assertIn(argv[1], ('aqua:apache/maven',))
                continue
            self.assertIn(argv[0], ('install', 'where'))
            backend, _, tv = argv[-1].partition(':')
            self.assertIn(backend, ('core', 'aqua'))
            tool, _, version = tv.partition('@')
            self.assertTrue(version and (valid_version(tool, version) or tool == 'apache/maven'))
        self.assertIn(['install', '--yes', 'core:python@3.9.25'], mise_calls)
        # Maven's newest 3.9.x, from its own list, by its aqua backend.
        self.assertIn(['install', '--yes', 'aqua:apache/maven@3.9.11'], mise_calls)

    def test_a_value_that_is_not_a_version_never_reaches_mise(self):
        for bad in ('ref:main', 'path:/etc', 'system', '18; touch x', 'latest', '../../x'):
            with self.subTest(bad=bad), self.assertRaises(RuntimeStop):
                self.installer().ensure('node', bad, compile_ok=False)
        self.assertEqual(fake_mise.calls(self.log), [])
        self.assertIsNone(self.installer().lookup('node', '../../etc'))

    def test_a_mise_that_is_not_the_pin_never_runs(self):
        self.pin.stop()
        ri._CHECKED.clear()
        with self.assertRaises(RuntimeStop) as got:
            self.installer().available('node')
        self.pin.start()
        self.assertIn('not the pinned mise', got.exception.sentence)
        self.assertEqual(fake_mise.calls(self.log), [])


class InstallTest(_Base):
    def test_a_failed_install_is_a_named_stop_and_leaves_no_entry(self):
        with self.assertRaises(RuntimeStop) as got:
            self.installer().ensure('python', '3.9.5', compile_ok=False)
        self.assertIn('python 3.9.5', got.exception.sentence)
        self.assertIn('no precompiled python', got.exception.sentence)
        self.assertNotIn('Version: 2026', got.exception.sentence)
        self.assertIsNone(self.installer().lookup('python', '3.9.5'))

    def test_the_marker_is_written_last_after_the_smoke_run(self):
        with self.assertRaises(RuntimeStop) as got:
            self.installer().ensure('node', '22.11.0', compile_ok=False)
        self.assertIn('does not run', got.exception.sentence)
        # Installed on disk, never loaded: not an entry, and wiped (F7: no partial builds kept).
        self.assertFalse(
            os.path.exists(
                os.path.join(self.store, 'native', 'mise', 'installs', 'node', '22.11.0')
            )
        )
        self.assertIsNone(self.installer().lookup('node', '22.11.0'))
        got = self.installer().ensure('node', '18.20.8', compile_ok=False)
        self.assertEqual(got.how, 'prebuilt')
        self.assertEqual(
            got.bin_dirs,
            (os.path.join(self.store, 'native', 'mise', 'installs', 'node', '18.20.8', 'bin'),),
        )
        hit = self.installer().lookup('node', '18.20.8')
        self.assertEqual((hit.how, hit.bin_dirs), ('store', got.bin_dirs))

    def test_a_compiled_runtime_must_load_its_extensions_not_just_print_a_version(self):
        # A Ruby 3.1.4 built on macOS 26 printed `ruby -v` fine with no `socket`, and `bundle`
        # died on it. The smoke loads what setup needs; Python 2 is `python`, never `python3`.
        inst = self.installer()
        inst._builders = lambda lang, build: {}  # hermetic: no pinned-builder download
        inst.ensure('ruby', '3.1.4', compile_ok=True)
        inst.ensure('python', '2.7.18', compile_ok=True)
        inner = os.path.join(self.store, 'native', 'mise', 'installs')
        with open(os.path.join(inner, 'ruby', '3.1.4', 'bin', 'ruby.args')) as fh:
            self.assertIn('require "socket"', fh.read())
        with open(os.path.join(inner, 'python', '2.7.18', 'bin', 'python.args')) as fh:
            self.assertIn('import ssl', fh.read())

    def test_an_install_missing_its_binary_is_a_named_stop_not_a_crash(self):
        inst = self.installer()
        real = inst._exec

        def gone(argv, **kw):
            if argv[0].endswith('/python3'):
                raise FileNotFoundError(2, 'No such file or directory', argv[0])
            return real(argv, **kw)

        inst._exec = gone
        with self.assertRaises(RuntimeStop) as stop:
            inst.ensure('python', '3.9.25', compile_ok=False)
        self.assertIn('has no python3', stop.exception.sentence)

    def test_a_ruby_backtrace_is_said_by_its_error_not_its_frames(self):
        err = ("<internal:kernel_require.rb>:85:in `require': cannot load such file -- socket "
               "(LoadError)\n\tfrom <internal:kernel_require.rb>:85:in `require'\n\tfrom -e:1:in `<main>'\n")  # fmt: skip
        self.assertIn('cannot load such file -- socket', ri._tail(err))

    def test_a_store_hit_runs_nothing(self):
        self.installer().ensure('node', '18.20.8', compile_ok=False)
        before = len(fake_mise.calls(self.log))
        self.assertEqual(self.installer().ensure('node', '18.20.8', compile_ok=False).how, 'store')
        self.assertEqual(len(fake_mise.calls(self.log)), before)

    def test_a_marker_whose_folder_is_gone_is_not_a_hit(self):
        import shutil

        self.installer().ensure('node', '18.20.8', compile_ok=False)
        shutil.rmtree(os.path.join(self.store, 'native', 'mise', 'installs', 'node', '18.20.8'))
        self.assertIsNone(self.installer().lookup('node', '18.20.8'))

    def test_a_timeout_is_a_named_stop(self):
        def slow(argv, **kw):
            if 'install' in argv:
                raise subprocess.TimeoutExpired(argv, kw.get('timeout'))
            return subprocess.run(argv, **kw)

        inst = ri.Installer(self.cfg, run=slow)
        with self.assertRaises(RuntimeStop) as got:
            inst.ensure('python', '3.12.8', compile_ok=False, timeout_s=1800)
        self.assertIn('took over 30 min', got.exception.sentence)

    def test_java_names_its_home_and_go_stays_local(self):
        got = self.installer().ensure('java', 'temurin-17.0.13+11', compile_ok=False)
        home = os.path.join(self.store, 'native', 'mise', 'installs', 'java', 'temurin-17.0.13+11')
        self.assertEqual(dict(got.env), {'JAVA_HOME': home})

    def test_rust_is_on_path_by_its_toolchain_never_the_rustup_proxies(self):
        got = self.installer().ensure('rust', '1.75.0', compile_ok=False)
        self.assertEqual(len(got.bin_dirs), 1)
        self.assertIn(os.path.join('rustup', 'toolchains', '1.75.0-'), got.bin_dirs[0])
        self.assertNotIn('cargo', got.bin_dirs[0])
        self.assertEqual(dict(got.env)['RUSTUP_TOOLCHAIN'], '1.75.0-aarch64-apple-darwin')


class CagePlaneTest(_Base):
    def test_the_cage_plane_runs_mise_in_the_fill_container_with_inner_paths(self):
        ran = []

        def run(argv, **kw):
            ran.append(argv)
            return subprocess.CompletedProcess(argv, 0, '1.0.0\n', '')

        cfg = ri.StoreConfig(root=self.store, inner='/opt/varic/runtimes', mise_bin=self.mise,
                             plane='cage', image='node:22', runtime_bin='docker', user='998:998')  # fmt: skip
        with mock.patch.dict(
            ri.MISE_SHA256, {ri._platform().replace('darwin', 'linux'): ri.sha256_of(self.mise)}
        ):
            ri.Installer(cfg, run=run).available('node')
        argv = ran[0]
        self.assertEqual(argv[:3], ['docker', 'run', '--rm'])
        self.assertIn(f'{self.store}/node_22:/opt/varic/runtimes:rw', argv)
        self.assertIn(f'{self.mise}:/opt/varic/mise:ro', argv)
        self.assertEqual(argv[argv.index('--entrypoint') + 1], '/opt/varic/mise')
        self.assertEqual(argv[-2:], ['ls-remote', 'core:node'])
        env = dict(
            a.split('=', 1) for a in (argv[i + 1] for i, t in enumerate(argv) if t == '--env')
        )
        self.assertEqual(env['MISE_DATA_DIR'], '/opt/varic/runtimes/mise')
        self.assertEqual(env['HOME'], '/build/home')
        self.assertEqual(env['MISE_CEILING_PATHS'], '/build/neutral')


if __name__ == '__main__':
    unittest.main()
