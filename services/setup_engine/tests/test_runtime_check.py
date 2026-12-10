"""Fix-round regressions for what an install is checked by (`runtime_check`) and how a fill
or the pre-step fails: the builder unpack on Python 3.10.12, Go's build-and-run smoke, a
compiled runtime's missing extension said plainly, no partial build kept, and any crash a
named stop.

Run: PYTHONPATH=services python -m unittest setup_engine.tests.test_runtime_check -v
"""

from __future__ import annotations

import io
import os
import shutil
import subprocess
import tarfile
import tempfile
import unittest
from unittest import mock

from setup_core.runtimes import Resolved, RuntimeStop
from setup_engine import runtime_check, runtime_prep
from setup_engine import runtime_install as ri
from setup_engine.tests import fake_mise
from setup_engine.tests.test_runtime_prep import FakeInstaller


def _tar(path: str, members: list) -> None:
    with tarfile.open(path, 'w:gz') as tar:
        for name, kind, link in members:
            info = tarfile.TarInfo(name)
            if kind == 'file':
                info.size = 2
                tar.addfile(info, io.BytesIO(b'hi'))
                continue
            info.type = tarfile.SYMTYPE if kind == 'sym' else tarfile.LNKTYPE
            info.linkname = link
            tar.addfile(info)


class _Tmp(unittest.TestCase):
    def setUp(self):
        self.tmp = os.path.realpath(tempfile.mkdtemp(prefix='varic-rtc-'))
        self.addCleanup(shutil.rmtree, self.tmp, True)


class UntarTest(_Tmp):
    def test_an_in_tree_relative_symlink_unpacks(self):
        # H1: a test box's Python 3.10.12 `filter='data'` refused pyenv's bin/pyenv -> ../libexec.
        archive = os.path.join(self.tmp, 'pyenv.tar.gz')
        _tar(archive, [('pyenv-2.8.15/libexec/pyenv', 'file', ''),
                       ('pyenv-2.8.15/bin/pyenv', 'sym', '../libexec/pyenv')])  # fmt: skip
        dest = os.path.join(self.tmp, 'out')
        os.makedirs(dest)
        runtime_check.untar(archive, dest)
        with open(os.path.join(dest, 'pyenv-2.8.15', 'bin', 'pyenv')) as fh:
            self.assertEqual(fh.read(), 'hi')

    def test_a_link_or_name_outside_the_folder_is_a_named_stop(self):
        for members in ([('x/evil', 'sym', '../../etc/passwd')], [('x/abs', 'sym', '/etc/passwd')],
                        [('../escape', 'file', '')], [('x/hard', 'hard', '../../etc/passwd')]):  # fmt: skip
            archive = os.path.join(self.tmp, 'bad.tar.gz')
            _tar(archive, members)
            with self.assertRaises(RuntimeStop) as stop:
                runtime_check.untar(archive, os.path.join(self.tmp, 'out'))
            self.assertIn('outside its folder', stop.exception.sentence)


class GoHelloTest(_Tmp):
    def _run(self, *, cgo_ok: bool):
        calls = []

        def exec_(argv, env):
            calls.append((argv, env.get('CGO_ENABLED')))
            if argv[1:2] == ['build']:
                return subprocess.CompletedProcess(argv, 0, '', '')
            ok = cgo_ok or calls[-2][1] == '0'
            return subprocess.CompletedProcess(argv, 0 if ok else 134, 'varic-ok\n' if ok else '',
                                               '' if ok else 'dyld: missing LC_UUID')  # fmt: skip

        got = runtime_check.go_hello(exec_, '/g/bin/go', host=self.tmp, inner='/b/tmp', env={})
        return got, calls

    def test_a_go_whose_programs_run_sets_nothing(self):
        got, calls = self._run(cgo_ok=True)
        self.assertEqual(got, [])
        self.assertEqual([c[0][0] for c in calls], ['/g/bin/go', '/b/tmp/hello'])
        with open(os.path.join(self.tmp, 'hello.go')) as fh:
            self.assertIn('"net"', fh.read())  # fmt alone links internally and hid F2

    def test_only_a_pure_go_build_loading_sets_cgo_off(self):
        # F2: go1.21.13 on macOS 26.5 -- `dyld: missing LC_UUID` unless CGO_ENABLED=0.
        got, _ = self._run(cgo_ok=False)
        self.assertEqual(got, [['CGO_ENABLED', '0']])

    def test_nothing_runs_is_a_stop(self):
        def exec_(argv, env):
            return subprocess.CompletedProcess(argv, 1, '', 'boom')

        with self.assertRaises(RuntimeStop) as stop:
            runtime_check.go_hello(exec_, '/g/go', host=self.tmp, inner='/b', env={})
        self.assertIn('does not run: boom', stop.exception.sentence)


class MacJdkTest(_Tmp):
    def _jdk(self, name, version):
        home = os.path.join(self.tmp, name, 'Contents', 'Home')
        os.makedirs(os.path.join(home, 'bin'))
        java = os.path.join(home, 'bin', 'java')
        with open(java, 'w') as fh:
            fh.write(f'#!/bin/sh\necho \'openjdk version "{version}" 2025-01-01\' >&2\n')
        os.chmod(java, 0o755)
        return home

    def test_an_installed_jdk_off_the_path_is_the_machines_own(self):
        # F6: zulu-17 sat in /Library/Java/JavaVirtualMachines beside a temurin-24 that
        # `/usr/bin/java` picked, so Varic downloaded a 17 the Mac already had.
        from setup_core.runtimes import Need

        home17 = self._jdk('zulu-17.jdk', '17.0.15')
        self._jdk('temurin-24.jdk', '24.0.1')
        with mock.patch.object(runtime_check, 'JVM_ROOTS', (self.tmp,)):
            got = runtime_check.machine_java(
                Need('java', '17', 'prefix', 'pom.xml'), subprocess.run
            )
            none = runtime_check.machine_java(
                Need('java', '21', 'prefix', 'pom.xml'), subprocess.run
            )
        self.assertEqual((got.version, got.how), ('17.0.15', 'machine'))
        self.assertEqual(dict(got.env), {'JAVA_HOME': home17})
        self.assertIsNone(none)

    def test_prep_puts_that_jdk_first_and_installs_nothing(self):
        with open(os.path.join(self.tmp, '.java-version'), 'w') as fh:
            fh.write('17\n')
        inst = FakeInstaller()
        jdk = Resolved('java', '17.0.15', '17', '.java-version', 'machine',
                       bin_dirs=('/J/bin',), env=(('JAVA_HOME', '/J'),))  # fmt: skip
        inst.image_has = lambda need: jdk
        got = runtime_prep.prepare(self.tmp, installer=inst)
        self.assertEqual((inst.ensured, got.path_prefix), ([], ['/J/bin']))
        self.assertEqual(got.env['JAVA_HOME'], '/J')
        self.assertEqual(got.record, {'java': {'version': '17.0.15', 'source': 'machine'}})


class InstallRowTest(_Tmp):
    def test_the_batch_is_one_row_named_with_its_size_or_its_compile(self):
        # F8: Auto showed `install python 3.9.25` twice and `install node 18.20.8` twice.
        for name, text in (('runtime.txt', 'python-3.9.25\n'), ('.nvmrc', '18.20.8\n')):
            with open(os.path.join(self.tmp, name), 'w') as fh:
                fh.write(text)
        events = []
        inst = FakeInstaller(available={'python': ['3.9.25'], 'node': ['18.20.8']})
        runtime_prep.prepare(self.tmp, installer=inst, emit=events.append)
        steps = [e for e in events if e['event'].startswith('step_')]
        label = 'Installing Python 3.9.25 and Node 18.20.8 (~190 MB)'
        self.assertEqual(steps, [{'event': 'step_started', 'id': label},
                                 {'event': 'step_finished', 'id': label, 'state': 'ok'}])  # fmt: skip
        from setup_core.runtimes import Need

        ruby = [(Need('ruby', '3.1.4', 'exact', '.ruby-version'), [('3.1.4', True)])]
        self.assertEqual(runtime_prep.install_label(ruby),
                         'Installing Ruby 3.1.4 (compiling, can take ~5 min)')  # fmt: skip


class InstallerTest(_Tmp):
    def setUp(self):
        super().setUp()
        fake_mise.fresh()
        self.store = os.path.join(self.tmp, 'store')
        self.mise, _ = fake_mise.make(os.path.join(self.tmp, 'bin'), nocgo=('go@1.21.13',),
                                      nosmoke=('ruby@3.1.4',))  # fmt: skip
        self.cfg = ri.StoreConfig(root=self.store, inner=os.path.join(self.store, 'native'),
                                  mise_bin=self.mise, plane='native')  # fmt: skip
        pin = fake_mise.pinned(self.mise)
        pin.start()
        self.addCleanup(pin.stop)

    def test_the_go_smoke_builds_and_runs_and_keeps_cgo_off_in_the_entry(self):
        got = ri.Installer(self.cfg).ensure('go', '1.21.13', compile_ok=False)
        self.assertEqual(dict(got.env), {'GOTOOLCHAIN': 'local', 'CGO_ENABLED': '0'})
        self.assertEqual(
            dict(ri.Installer(self.cfg).lookup('go', '1.21.13').env)['CGO_ENABLED'], '0'
        )
        self.assertNotIn('CGO_ENABLED',
                         dict(ri.Installer(self.cfg).ensure('go', '1.22.1', compile_ok=False).env))  # fmt: skip

    def test_a_ruby_without_socket_is_said_plainly_and_leaves_nothing(self):
        # F7: the stop embedded `<internal:…kernel_require.rb>` frames and kept the GBs.
        inst = ri.Installer(self.cfg)
        inst._builders = lambda lang, build: {}
        err = ("<internal:/s/lib/ruby/3.1.0/rubygems/core_ext/kernel_require.rb>:85:in `require':"
               ' cannot load such file -- socket (LoadError)')  # fmt: skip
        real = inst._exec

        def smoke(argv, **kw):
            if argv[0].endswith('/ruby'):
                return subprocess.CompletedProcess(argv, 1, '', err)
            return real(argv, **kw)

        inst._exec = smoke
        # The sentence's Mac, not the installer's: the pinned mise is checked for the real OS.
        mac = mock.Mock(system=lambda: 'Darwin', mac_ver=lambda: ('26.5.2', '', ''))
        with mock.patch.object(runtime_check, 'platform', mac):
            with self.assertRaises(RuntimeStop) as stop:
                inst.ensure('ruby', '3.1.4', compile_ok=True)
        text = stop.exception.sentence
        self.assertTrue(stop.exception.whole)
        self.assertEqual(text, 'Ruby 3.1.4 built without the `socket` extension on this Mac '
                               '(macOS 26). Install Ruby 3.1.4 yourself (e.g. with Homebrew '
                               'openssl) and put it on PATH, or use a newer Ruby the repository '
                               'allows.')  # fmt: skip
        self.assertNotIn('<internal:', text)
        self.assertFalse(
            os.path.exists(os.path.join(self.cfg.inner, 'mise', 'installs', 'ruby', '3.1.4'))
        )


class PrepStopTest(_Tmp):
    def _need_go(self):
        with open(os.path.join(self.tmp, 'go.mod'), 'w') as fh:
            fh.write('module x\n\ngo 1.21.13\n')

    def test_an_unexpected_crash_in_an_install_is_a_named_stop(self):
        # H1's effect: a LinkOutsideDestinationError surfaced as a bare "run stopped".
        self._need_go()
        inst = FakeInstaller(available={'go': ['1.21.13']})
        inst.ensure = mock.Mock(side_effect=tarfile.LinkOutsideDestinationError(
            tarfile.TarInfo('pyenv-2.8.15/bin/pyenv'), '/x'))  # fmt: skip
        with self.assertRaises(RuntimeStop) as stop, self.assertLogs(runtime_prep.log, 'ERROR'):
            runtime_prep.prepare(self.tmp, installer=inst)
        self.assertIn('go@1.21.13', stop.exception.sentence)
        self.assertIn('LinkOutsideDestinationError', stop.exception.sentence)
        self.assertEqual(inst.released, 1)

    def test_a_crash_before_any_install_is_a_named_stop_too(self):
        self._need_go()
        inst = FakeInstaller()
        inst.available = mock.Mock(side_effect=KeyError('boom'))
        with self.assertRaises(RuntimeStop) as stop, self.assertLogs(runtime_prep.log, 'ERROR'):
            runtime_prep.prepare(self.tmp, installer=inst)
        self.assertIn('Go 1.21.13', stop.exception.sentence)
        self.assertIn('KeyError', stop.exception.sentence)

    def test_a_whole_stop_is_said_as_it_stands(self):
        self._need_go()
        inst = FakeInstaller(available={'go': ['1.21.13']})
        inst.ensure = mock.Mock(side_effect=RuntimeStop('Exactly this.', whole=True))
        with self.assertRaises(RuntimeStop) as stop:
            runtime_prep.prepare(self.tmp, installer=inst)
        self.assertEqual(stop.exception.sentence, 'Exactly this.')

    def test_a_cgo_project_on_a_cgo_broken_go_stops(self):
        self._need_go()
        with open(os.path.join(self.tmp, 'db.go'), 'w') as fh:
            fh.write('package main\n\n// #include <sqlite3.h>\nimport "C"\n')
        inst = FakeInstaller(available={'go': ['1.21.13']})
        inst.ensure = mock.Mock(return_value=Resolved(
            'go', '1.21.13', '', '', 'prebuilt', env=(('CGO_ENABLED', '0'),)))  # fmt: skip
        with self.assertRaises(RuntimeStop) as stop:
            runtime_prep.prepare(self.tmp, installer=inst)
        self.assertIn('uses cgo', stop.exception.sentence)
        os.remove(os.path.join(self.tmp, 'db.go'))
        got = runtime_prep.prepare(self.tmp, installer=inst)
        self.assertIn('CGO_ENABLED=0 is set by Varic', got.facts)


if __name__ == '__main__':
    unittest.main()
