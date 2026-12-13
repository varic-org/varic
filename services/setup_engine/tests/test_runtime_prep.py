"""The pre-step's policy over a fake installer: what it installs, in which order, when it asks,
and how it stops (plan §1.5, §1.6, §1.10). The real installer is test_runtime_install's.

Run: PYTHONPATH=services python -m unittest setup_engine.tests.test_runtime_prep -v
"""

from __future__ import annotations

import os
import shutil
import tempfile
import unittest

from setup_core.runtimes import Resolved, RuntimeStop
from setup_engine import runtime_prep
from setup_engine.runtime_install import StoreConfig


class FakeInstaller:
    def __init__(self, plane='native', *, available=None, image=None, store=(), fails=()):
        self.cfg = StoreConfig(root='/S', inner='/opt/varic/runtimes' if plane == 'cage' else '/S/native',
                               mise_bin='/m', plane=plane, image='node:22' if plane == 'cage' else '')  # fmt: skip
        self.store = type(
            'St', (), {'root': '/S', 'dir': '/S/node_22' if plane == 'cage' else '/S/native'}
        )()
        self._available = available or {}
        self._image = image or {}
        self._store = set(store)
        self._fails = set(fails)
        self.ensured, self.released, self.listed = [], 0, []

    def available(self, lang, need=None):
        self.listed.append(lang)
        return list(self._available.get(lang, []))

    def image_has(self, need):
        v = self._image.get(need.lang)
        return Resolved(need.lang, v, need.spec, need.source, 'machine') if v else None

    def _r(self, lang, version, how):
        bins = (f'{self.cfg.inner}/mise/installs/{lang}/{version}/bin',)
        env = (('JAVA_HOME', f'{self.cfg.inner}/j'),) if lang == 'java' else ()
        return Resolved(lang, version, '', '', how, bin_dirs=bins, env=env)

    def lookup(self, lang, version):
        return self._r(lang, version, 'store') if f'{lang}@{version}' in self._store else None

    def ensure(self, lang, version, *, compile_ok, extras=(), timeout_s=0):
        self.ensured.append((lang, version, compile_ok))
        if f'{lang}@{version}' in self._fails:
            raise RuntimeStop(f'Varic could not install {lang} {version} on this machine: no.')
        return self._r(lang, version, 'compiled' if compile_ok else 'prebuilt')

    def release(self):
        self.released += 1


class _Repo(unittest.TestCase):
    def setUp(self):
        self.root = tempfile.mkdtemp(prefix='varic-prep-')
        self.addCleanup(shutil.rmtree, self.root, True)

    def put(self, rel, text=''):
        path = os.path.join(self.root, rel)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, 'w') as fh:
            fh.write(text)

    def prep(self, inst, consent=None, prior=None):
        return runtime_prep.prepare(self.root, installer=inst, consent=consent, prior=prior)


class ResolutionTest(_Repo):
    def test_nothing_declared_means_nothing_at_all(self):
        inst = FakeInstaller()
        got = self.prep(inst, consent=lambda *a: self.fail('asked'))
        self.assertEqual((got.resolved, got.facts, got.path_prefix, inst.listed), ([], '', [], []))

    def test_an_exact_pin_with_no_prebuilt_takes_the_newest_patch_and_says_so(self):
        self.put('runtime.txt', 'python-3.9.5\n')
        inst = FakeInstaller(available={'python': ['3.9.21', '3.9.25', '3.12.8']})
        got = self.prep(inst)
        self.assertEqual(inst.ensured, [('python', '3.9.25', False)])
        self.assertEqual(got.record, {'python': {'version': '3.9.25', 'source': 'store'}})
        # Said once, by the facts block, with nothing doubled from a Resolved note.
        self.assertIn('there is no prebuilt 3.9.5 here, so the newest 3.9.', got.facts)
        self.assertNotIn('..', got.facts)
        self.assertIn('runtime.txt', got.facts)

    def test_prebuilt_first_then_a_compile_for_python_and_ruby_only(self):
        self.put('.python-version', '2.7.18\n')
        inst = FakeInstaller(available={'python': ['3.12.8']})
        got = self.prep(inst)
        self.assertEqual(inst.ensured, [('python', '2.7.18', True)])
        self.assertEqual(got.resolved[0].how, 'compiled')
        self.put('.python-version', '')
        self.put('go.mod', 'module x\n\ngo 1.21.6\n')
        inst = FakeInstaller(available={'go': ['1.22.1']})
        with self.assertRaises(RuntimeStop) as stop:
            self.prep(inst)
        self.assertEqual(inst.ensured, [])
        self.assertIn('Go 1.21.6', stop.exception.sentence)
        self.assertIn('`go.mod`', stop.exception.sentence)

    def test_a_failed_install_tries_the_next_prebuilt_then_stops_by_name(self):
        self.put('.python-version', '3.9.5\n')
        inst = FakeInstaller(available={'python': ['3.9.24', '3.9.25']},
                             fails=('python@3.9.25', 'python@3.9.24', 'python@3.9.5'))  # fmt: skip
        with self.assertRaises(RuntimeStop) as stop:
            self.prep(inst)
        self.assertEqual(inst.ensured, [('python', '3.9.25', False), ('python', '3.9.24', False),
                                        ('python', '3.9.5', True)])  # fmt: skip
        text = stop.exception.sentence
        for part in ('Python 3.9.5', '`.python-version`', 'could not install python 3.9.5',
                     'rather than let setup improvise', 'put it on your PATH'):  # fmt: skip
            self.assertIn(part, text)
        self.assertEqual(inst.released, 1)

    def test_what_the_machine_or_image_already_runs_is_used_and_nothing_installed(self):
        self.put('frontend/.nvmrc', '18\n')
        inst = FakeInstaller(image={'node': '18.19.0'})
        got = self.prep(inst, consent=lambda *a: self.fail('asked'))
        self.assertEqual((inst.ensured, inst.listed), ([], []))
        self.assertEqual(got.record, {'node': {'version': '18.19.0', 'source': 'machine'}})
        self.assertEqual(got.path_prefix, [])
        self.assertEqual(got.mounts, [])

    def test_the_last_saved_version_is_reused_from_the_store_offline(self):
        self.put('.nvmrc', '18\n')
        inst = FakeInstaller(store=('node@18.20.4',))
        got = self.prep(inst, prior={'node': '18.20.4'}, consent=lambda *a: self.fail('asked'))
        self.assertEqual((inst.ensured, inst.listed), ([], []))
        self.assertEqual(got.resolved[0].how, 'store')
        self.assertEqual(got.record, {'node': {'version': '18.20.4', 'source': 'store'}})

    def test_a_prior_that_no_longer_satisfies_is_ignored(self):
        self.put('.nvmrc', '20\n')
        inst = FakeInstaller(available={'node': ['20.11.1']}, store=('node@18.20.4',))
        self.assertEqual(
            self.prep(inst, prior={'node': '18.20.4'}).record,
            {'node': {'version': '20.11.1', 'source': 'store'}},
        )

    def test_no_installer_means_detection_and_a_sentence(self):
        self.put('.nvmrc', '18\n')
        got = runtime_prep.prepare(self.root, installer=None)
        self.assertEqual(got.resolved, [])
        self.assertIn('cannot install runtimes on this machine', got.facts)
        self.assertIn('blocked_by', got.facts)


class ConsentTest(_Repo):
    def setUp(self):
        super().setUp()
        self.put('runtime.txt', 'python-3.9.5\n')
        self.put('frontend/.nvmrc', '18\n')
        self.avail = {'python': ['3.9.25'], 'node': ['18.20.8']}
        self.asked = []

    def ask(self, answer):
        def consent(argv, verdict, reason):
            self.asked.append((argv, verdict, reason))
            return answer

        return consent

    def test_one_question_lists_every_version_where_and_how_big(self):
        inst = FakeInstaller(available=self.avail)
        got = self.prep(inst, consent=self.ask(True))
        self.assertEqual(len(self.asked), 1)
        argv, verdict, reason = self.asked[0]
        self.assertEqual(argv, ['varic-runtimes', 'install', 'python@3.9.25', 'node@18.20.8'])
        self.assertEqual(verdict, 'ask')
        self.assertIn('/S', reason)
        self.assertIn('MB', reason)
        self.assertEqual(
            got.record,
            {
                'python': {'version': '3.9.25', 'source': 'store'},
                'node': {'version': '18.20.8', 'source': 'store'},
            },
        )

    def test_no_answer_yet_pauses_and_installs_nothing(self):
        inst = FakeInstaller(available=self.avail)
        self.assertIsNone(self.prep(inst, consent=self.ask(None)))
        self.assertEqual((inst.ensured, inst.released), ([], 1))

    def test_no_is_a_named_stop(self):
        inst = FakeInstaller(available=self.avail)
        with self.assertRaises(RuntimeStop) as stop:
            self.prep(inst, consent=self.ask(False))
        self.assertIn('You said no to installing Python 3.9.25', stop.exception.sentence)
        self.assertIn('`frontend/.nvmrc`', stop.exception.sentence)
        self.assertEqual(inst.ensured, [])

    def test_already_in_the_store_asks_nothing(self):
        inst = FakeInstaller(available=self.avail, store=('python@3.9.25', 'node@18.20.8'))
        got = self.prep(inst, consent=self.ask(True))
        self.assertEqual((self.asked, inst.ensured), ([], []))
        self.assertEqual([r.how for r in got.resolved], ['store', 'store'])

    def test_only_what_is_missing_is_asked_about(self):
        inst = FakeInstaller(available=self.avail, store=('node@18.20.8',))
        self.prep(inst, consent=self.ask(True))
        self.assertEqual(self.asked[0][0], ['varic-runtimes', 'install', 'python@3.9.25'])


class AssembleTest(_Repo):
    def test_the_cage_mounts_the_store_read_only_and_leads_path(self):
        self.put('.ruby-version', '')
        self.put('frontend/.nvmrc', '18\n')
        inst = FakeInstaller('cage', available={'node': ['18.20.8']})
        got = self.prep(inst)
        self.assertEqual(got.mounts, [('/S/node_22', '/opt/varic/runtimes', 'ro')])
        self.assertEqual(got.path_prefix, ['/opt/varic/runtimes/mise/installs/node/18.20.8/bin'])
        self.assertEqual(got.store, '')
        self.assertNotIn('VARIC_RUNTIME_STORE', got.env)

    def test_the_laptop_names_its_store_for_the_sandbox(self):
        self.put('.nvmrc', '18\n')
        got = self.prep(FakeInstaller(available={'node': ['18.20.8']}))
        self.assertEqual(got.env['VARIC_RUNTIME_STORE'], '/S')
        self.assertEqual(got.store, '/S')
        self.assertEqual(got.mounts, [])

    def test_caches_go_under_the_cages_home(self):
        r = Resolved('ruby', '3.3.6', '', '', 'prebuilt')
        env, path = runtime_prep._plane_env('cage', r)
        self.assertEqual(env, {'GEM_HOME': '/tmp/home/.gem/3.3.6'})
        self.assertEqual(path, ['/tmp/home/.gem/3.3.6/bin'])
        self.assertEqual(runtime_prep._plane_env('cage', Resolved('rust', '1', '', '', 'p'))[0],
                         {'CARGO_HOME': '/tmp/home/.cargo'})  # fmt: skip
        env, _ = runtime_prep._plane_env('native', Resolved('go', '1.21.6', '', '', 'p'))
        self.assertTrue(env['GOPATH'].endswith(os.path.join('.cache', 'varic-go')))


class ProvidedByTheRepoImageTest(_Repo):
    """The repository's own image decides its runtimes: what it carries is used as it is."""

    def test_a_provided_language_is_the_images_whatever_the_file_pins(self):
        self.put('.python-version', '3.12.1\n')
        self.put('.nvmrc', '18\n')
        inst = FakeInstaller('cage', image={'python': '3.11.9'}, available={'node': ['18.20.8']})
        got = runtime_prep.prepare(self.root, installer=inst, provided=frozenset({'python'}))
        self.assertEqual(
            {r.lang: r.version for r in got.resolved}, {'python': '3.11.9', 'node': '18.20.8'}
        )
        self.assertEqual(inst.ensured, [('node', '18.20.8', False)])

    def test_with_no_store_only_what_it_lacks_is_said(self):
        self.put('.python-version', '3.12.1\n')
        got = runtime_prep.prepare(self.root, installer=None, provided=frozenset({'python'}))
        self.assertEqual(got.facts, '')


class RepoImageWordsTest(_Repo):
    def test_a_musl_image_is_said_as_it_is_not_as_not_configured(self):
        self.put('.python-version', '3.12.1\n')
        got = runtime_prep.prepare(self.root, installer=None, unavailable=runtime_prep.NO_GLIBC)
        self.assertNotIn('not configured', got.facts)
        self.assertIn('glibc', got.facts)

    def test_the_prompt_says_the_image_carries_its_runtimes(self):
        from setup_engine.agent_prompt import task_prompt

        flat = ' '.join(task_prompt('/app', contained=True, image=True).split())
        self.assertNotIn('already installed, read-only, under /opt/varic/runtimes', flat)
        self.assertIn("come with this repository's own image", flat)
        usual = ' '.join(task_prompt('/work/app', contained=True).split())
        self.assertIn('already installed, read-only, under /opt/varic/runtimes', usual)


if __name__ == '__main__':
    unittest.main()
