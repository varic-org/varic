"""What QA broke in the repository's-own-image path (PR #1186), pinned so it stays fixed.

- A Dockerfile is built only when it and its context really are inside the repository: a
  symlink or an absolute path to a host file would put that file's lines in the thread.
- The code path is a dedicated folder, never a system path or a parent of one.
- Only Varic's own card is the project's choice, a yes to it grants nothing else, and only a
  plain yes or no is kept.
- The container's anonymous volumes go with it; older images go, the one in use stays.

Run: PYTHONPATH=services python -m unittest setup_engine.tests.test_repo_image_guards -v
"""

import os
import shutil
import subprocess
import tempfile
import threading
import time
import unittest
from unittest import mock

from setup_core import ask_keys, compose_app, repo_image
from setup_engine import image_build, image_turn
from setup_engine.inbox import Inbox
from setup_engine.tests.test_cage import _cage, _enabled
from setup_engine.tests.test_image_turn import _Turn
from setup_engine.tests.test_varic_service import _only


class ContainmentTest(unittest.TestCase):
    def test_a_symlinked_dockerfile_outside_the_repo_is_not_built(self):
        with tempfile.TemporaryDirectory() as d:
            secret = os.path.join(d, 'secret')
            open(secret, 'w').write('TOKEN=x\n')
            repo = os.path.join(d, 'repo')
            os.mkdir(repo)
            os.symlink(secret, os.path.join(repo, 'Dockerfile'))
            self.assertIsNone(repo_image.find(repo))

    def test_an_absolute_compose_dockerfile_is_not_built(self):
        with tempfile.TemporaryDirectory() as repo:
            open(os.path.join(repo, 'compose.yaml'), 'w').write(
                'services:\n  web:\n    build:\n      context: .\n      dockerfile: /etc/hosts\n'
                '    volumes:\n      - .:/app\n'
            )
            self.assertIsNone(repo_image.find(repo))

    def test_a_symlink_that_stays_inside_the_repo_is_fine(self):
        with tempfile.TemporaryDirectory() as repo:
            os.mkdir(os.path.join(repo, 'docker'))
            open(os.path.join(repo, 'docker', 'Dockerfile'), 'w').write('FROM debian\n')
            os.symlink('docker/Dockerfile', os.path.join(repo, 'Dockerfile'))
            self.assertEqual(repo_image.find(repo).dockerfile, 'Dockerfile')


class CodePathTest(unittest.TestCase):
    def test_a_workdir_over_varic_or_system_paths_is_not_the_root(self):
        for wd in ('/', '/opt', '/usr', '/home', '/var', '/opt/varic', '/usr/bin', '/tmp/x'):
            with self.subTest(wd=wd):
                self.assertNotEqual(image_build._where('', wd), wd)
                self.assertTrue(compose_app.reserved(wd))

    def test_a_dedicated_app_folder_is(self):
        for wd in ('/app', '/code', '/usr/src/app', '/srv/app', '/var/www/html'):
            with self.subTest(wd=wd):
                self.assertEqual(image_build._where('', wd), wd)


class GrantLeakTest(unittest.TestCase):
    def test_the_repo_image_yes_grants_nothing_else(self):
        ib = Inbox(hold_s=2)

        def answer():
            time.sleep(0.2)
            ib.answer(ib.pending()[0]['id'], 'yes')

        threading.Thread(target=answer).start()
        ib.ask('own image?', options=('yes', 'no'), kind='permission', name='docker build .',
               key='repo-image:7')  # fmt: skip
        said, _ = ib.ask_tool({'question': 'May I start the server on port 7?'})
        self.assertNotIn('already said yes', said)

    def test_an_agent_command_never_carries_a_varic_key(self):
        ib = Inbox(hold_s=0.1)
        ib.consent(['env', 'repo-image:7'], 'ask', 'why')
        (ask,) = ib.pending()
        self.assertFalse(ask_keys.never_auto(ask['key']), ask['key'])
        self.assertNotIn('origin', ask)


class ChoiceTest(unittest.TestCase):
    def test_only_a_plain_yes_or_no_is_a_choice(self):
        self.assertEqual([ask_keys.choice(v) for v in ('yes', ' YES ', 'no', 'No')],
                         ['yes', 'yes', 'no', 'no'])  # fmt: skip
        for v in ('n', 'y', 'ok', '', None, 'yes please', 'yes (Auto)'):
            self.assertEqual(ask_keys.choice(v), '', v)


class TurnTest(_Turn):
    def test_the_card_is_varics_own(self):
        image_turn.open_(self.conv(answer='yes'))
        self.assertEqual(self.asked[0]['origin'], ask_keys.VARIC)

    def test_an_answer_that_is_not_yes_or_no_is_the_usual_setup(self):
        self.assertIsNone(image_turn.open_(self.conv(answer='n')))
        self.assertEqual(self.built, [])

    def test_stop_while_the_card_is_open_says_stopped(self):
        conv = self.conv(idle_s=5)
        threading.Timer(0.3, conv.cancel.set).start()
        self.assertIsNone(image_turn.open_(conv))
        self.assertEqual(self.said[-1], 'Stopped.')

    def test_the_store_follows_the_images_libc(self):
        self.carried.libc = '2.36'
        got = image_turn.open_(self.conv(allowed='yes'))
        self.assertEqual(got.store, 'varic-repo-p7-glibc2.36')


class VolumesGoWithTheContainerTest(unittest.TestCase):
    def test_close_removes_the_containers_anonymous_volumes(self):
        with _enabled():
            m = _cage('/tmp/checkout')
        m._started = True
        with mock.patch('setup_engine.cage.subprocess.run') as run:
            m.close()
        self.assertEqual(run.call_args.args[0], ['podman', 'rm', '--force', '--volumes', m.name])


class PruneTest(unittest.TestCase):
    def test_only_images_older_than_the_one_just_built(self):
        with mock.patch.object(image_build.subprocess, 'run') as run:
            run.return_value = mock.Mock(stdout='')
            image_build.prune('docker', 7, 'varic-repo/p7:new')
        self.assertIn('before=varic-repo/p7:new', run.call_args_list[0].args[0])


class ProbeTrialTest(unittest.TestCase):
    def test_a_root_the_cage_cannot_start_in_is_said_by_the_probe(self):
        calls = []

        def run(argv, **_kw):
            calls.append(argv)
            if argv[1] == 'image':
                return mock.Mock(returncode=0, stdout='/app\n', stderr='')
            if '--volume' in argv:
                return mock.Mock(returncode=126, stdout='', stderr='mount denied')
            return mock.Mock(returncode=0, stdout='missing=\nglibc=2.36\n', stderr='')

        with mock.patch.object(image_build.subprocess, 'run', side_effect=run):
            why = image_build.probe('docker', 't', mount='', workspace='/w')
        self.assertIn('mount denied', why)
        trial = next(c for c in calls if '--volume' in c)
        self.assertIn('/w:/app:ro', trial)
        self.assertEqual(trial[trial.index('--workdir') + 1], '/app')


class DownloadFailureTest(unittest.TestCase):
    def test_a_failed_python_download_is_one_line_not_a_traceback(self):
        from setup_engine import container

        d = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, d, True)
        fns = subprocess.run(['sed', '-n', '/^die()/p;/^fetch()/,/^}/p', container.SERVICE_SH],
                             capture_output=True, text=True).stdout  # fmt: skip
        done = subprocess.run(['/bin/sh', '-c', f'{fns}\nfetch "file://{d}/nope" "{d}/x"'],
                              capture_output=True, text=True, env={'PATH': _only(d, 'python3')})  # fmt: skip
        self.assertNotEqual(done.returncode, 0)
        self.assertNotIn('Traceback', done.stderr)
        self.assertIn('varic-service: could not download', done.stderr)


class ArchitectReviewTest(_Turn):
    """Architect review of #1186: never a Varic-made `blocked_by`, never a root-owned dep folder,
    nothing more after Stop, and a build that timed out is not retried until it changes."""

    def test_a_musl_image_missing_a_declared_runtime_is_the_usual_setup(self):
        self.put('.nvmrc', '20\n')
        self.carried.glibc = False
        self.assertIsNone(image_turn.open_(self.conv(allowed='yes')))
        self.assertIn('Node', self.said[-1])
        self.assertIn('glibc', self.said[-1])

    def test_a_musl_image_that_has_every_declared_runtime_is_used(self):
        self.put('.python-version', '3.11\n')
        self.carried.glibc = False
        self.assertIsNotNone(image_turn.open_(self.conv(allowed='yes')))

    def test_a_dep_folder_the_cage_user_cannot_write_is_not_kept(self):
        root = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, root, True)
        for d, mode in (('node_modules', 0o555), ('.venv', 0o755)):
            os.mkdir(os.path.join(root, d))
            os.chmod(os.path.join(root, d), mode)
        self.addCleanup(os.chmod, os.path.join(root, 'node_modules'), 0o755)
        done = subprocess.run(['/bin/sh', '-c', image_build.PROBE_SH, 'sh', root],
                              capture_output=True, text=True)  # fmt: skip
        self.assertIn('dep=.venv', done.stdout)
        self.assertNotIn('dep=node_modules', done.stdout)


class StopBeforeTheCageTest(unittest.TestCase):
    def test_stop_during_the_image_turn_opens_nothing_more(self):
        from setup_engine import agent as setup_agent
        from setup_engine import conversation, runtime_turn

        repo = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, repo, True)
        cancel = threading.Event()
        machine = mock.Mock()
        with mock.patch.object(setup_agent, 'setup_model', return_value='m'):
            conv = conversation.Conversation(repo, cancel=cancel, machine=machine)
        with (
            mock.patch.object(image_turn, 'open_', side_effect=lambda c: cancel.set()),
            mock.patch.object(runtime_turn, 'open_') as prep,
        ):
            conv.run()
        prep.assert_not_called()
        machine.assert_not_called()


class TimedOutBuildTest(unittest.TestCase):
    def setUp(self):
        from setup_engine.home_harness import isolate_home

        isolate_home(self)

    def test_a_timed_out_build_is_skipped_until_its_dockerfile_changes(self):
        src = repo_image.Source('dockerfile', 'Dockerfile', '.', 'Dockerfile')
        ran = []

        def slow(argv, **kw):
            ran.append(argv)
            return None, 'step 9', 'timeout'

        with mock.patch.object(image_build, '_run', side_effect=slow):
            first = image_build.build('docker', '/r', src, 'varic-repo/p7:aaa', timeout_s=60)
            again = image_build.build('docker', '/r', src, 'varic-repo/p7:aaa', timeout_s=60)
            other = image_build.build('docker', '/r', src, 'varic-repo/p7:bbb', timeout_s=60)
        self.assertIn('longer than', first)
        self.assertIn('until `Dockerfile` changes', again)
        self.assertEqual(len(ran), 2, 'the same Dockerfile was built again')
        self.assertIn('longer than', other)


if __name__ == '__main__':
    unittest.main()
