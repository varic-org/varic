"""Run: PYTHONPATH=services python -m unittest host_agent.tests.test_scan_unit -v"""

import hashlib
import json
import os
import shutil
import stat
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))

from agents_core.harnesses import Pi
from host_agent import config, scan_unit

SERVICES = Path(__file__).parents[2]
FOUND = '## tests\n\n### location\n\nTests live in tests/. Evidence: README.md'

# A pi that records how it was started and answers with what `says.txt` beside it holds.
STUB_PI = f"""
import json, os, sys
from pathlib import Path
here = Path(__file__).parent
sys.path.insert(0, {str(SERVICES / 'agents_core/tests')!r})
import agents_fake_pi as fake
if '--version' in sys.argv:
    print('0.0.0-fake'); sys.exit(0)
json.loads(sys.stdin.buffer.readline())
(here / 'seen.json').write_text(json.dumps({{'argv': sys.argv[1:], 'cwd': os.getcwd()}}))
for event in fake.transcript((here / 'says.txt').read_text()):
    fake.emit(event)
"""


def _git(cwd, *args):
    return subprocess.run(
        ['git', '-c', 'user.name=t', '-c', 'user.email=t@example.com', *args],
        cwd=cwd, check=True, capture_output=True, text=True,
    ).stdout.strip()  # fmt: skip


def _files(root) -> dict:
    """Every path under `root`, `.git` included: its type, mode and content hash."""
    seen = {}
    for base, dirs, names in os.walk(root):
        for name in dirs + names:
            path = os.path.join(base, name)
            st = os.lstat(path)
            rel = os.path.relpath(path, root)
            if stat.S_ISLNK(st.st_mode):
                seen[rel] = ('link', os.readlink(path))
            elif stat.S_ISDIR(st.st_mode):
                seen[rel] = ('dir', stat.S_IMODE(st.st_mode))
            else:
                digest = hashlib.sha256(Path(path).read_bytes()).hexdigest()
                seen[rel] = ('file', stat.S_IMODE(st.st_mode), digest)
    return seen


def _git_view(repo) -> dict:
    return {
        'status': _git(repo, '--no-optional-locks', 'status', '--porcelain'),
        'branch': _git(repo, 'symbolic-ref', '--short', 'HEAD'),
        'head': _git(repo, 'rev-parse', 'HEAD'),
        'stash': _git(repo, 'stash', 'list'),
        'refs': _git(repo, 'for-each-ref'),
    }


class PromptTests(unittest.TestCase):
    def test_the_prompt_names_the_markers_every_section_and_forbids_writing(self):
        prompt = scan_unit.prompt()
        self.assertIn('<<<RULEBOOK>>>', prompt)
        self.assertIn('<<<END>>>', prompt)
        for section in scan_unit.SECTIONS:
            self.assertIn(section, prompt)
        self.assertIn('Do NOT write, create, or edit ANY file', prompt)

    def test_the_persona_is_the_auditor_the_repo_ships_byte_for_byte(self):
        shipped = SERVICES.parent / '.claude/agents/auditor.md'
        self.assertEqual(scan_unit.PERSONA.read_bytes(), shipped.read_bytes())

    def test_the_persona_drops_its_frontmatter_and_what_only_this_repo_has(self):
        persona = scan_unit.persona()
        self.assertFalse(persona.startswith('---'))
        self.assertNotIn('\nname:', persona[:200])
        for own in ('graphify', 'gate_audit', 'GATE_GAPS'):
            self.assertNotIn(own, persona)
        self.assertGreater(len(persona), 500)


class ParseTests(unittest.TestCase):
    def test_a_block_is_read_and_what_surrounds_it_dropped(self):
        text = f'blah blah\n<<<RULEBOOK>>>\n{FOUND}\n<<<END>>>\ntrailing'
        self.assertEqual(scan_unit.parse(text), FOUND)

    def test_no_block_or_an_empty_one_is_nothing(self):
        self.assertIsNone(scan_unit.parse('no markers here'))
        self.assertIsNone(scan_unit.parse('<<<RULEBOOK>>>  \n\n  <<<END>>>'))

    def test_an_empty_block_says_nothing_was_found_not_that_it_was_unreadable(self):
        self.assertEqual(scan_unit.failure('<<<RULEBOOK>>>\n<<<END>>>'), scan_unit.NOTHING_FOUND)
        self.assertEqual(scan_unit.failure('no markers here'), scan_unit.UNREADABLE)

    def test_a_marker_with_a_missing_bracket_still_parses(self):
        for opening, closing in (('<<<RULEBOOK>>', '<<<END>>>'), ('<<RULEBOOK>>>', '<<END>>'),
                                 ('<<< RULEBOOK >>>', '<<<END>>')):  # fmt: skip
            with self.subTest(opening=opening, closing=closing):
                found = scan_unit.parse(f'x\n{opening}\n## tests\n\nok\n{closing}\n')
                self.assertEqual(found, '## tests\n\nok')

    def test_an_echoed_example_before_the_block_is_not_the_block(self):
        text = (
            'The output goes between <<<RULEBOOK>>> and <<<END>>>, so:\n'
            '<<<RULEBOOK>>>\n## tests\n\nthe real one\n<<<END>>>'
        )
        self.assertEqual(scan_unit.parse(text), '## tests\n\nthe real one')

    def test_an_empty_echoed_block_after_the_real_one_is_skipped(self):
        text = '<<<RULEBOOK>>>\n## tests\n\nreal\n<<<END>>>\nDone: <<<RULEBOOK>>> <<<END>>>'
        self.assertEqual(scan_unit.parse(text), '## tests\n\nreal')

    def test_an_opening_marker_mentioned_in_prose_is_skipped(self):
        text = 'I will emit <<<RULEBOOK>>> now.\n<<<RULEBOOK>>>\n## tests\n\nreal\n<<<END>>>'
        self.assertEqual(scan_unit.parse(text), '## tests\n\nreal')


class FakeClient:
    def __init__(self, spec):
        self.spec, self.frames, self.results = spec, [], []

    def scan(self, work_id):
        return self.spec

    def progress(self, work_id, *, seq, frames, phase='', **kw):
        self.frames += frames
        return {}

    def result(self, work_id, payload):
        self.results.append(payload)


class _Folder(unittest.TestCase):
    def setUp(self):
        self.tmp = os.path.realpath(tempfile.mkdtemp(prefix='varic-scan-'))
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)
        stub = Path(self.tmp, 'stub', 'pi.py')
        stub.parent.mkdir()
        stub.write_text(STUB_PI)
        self.seen, self.says = stub.with_name('seen.json'), stub.with_name('says.txt')
        self.says.write_text(f'Here it is.\n<<<RULEBOOK>>>\n{FOUND}\n<<<END>>>')
        env = mock.patch.dict(
            os.environ, {'GIT_CONFIG_GLOBAL': os.devnull, 'GIT_CONFIG_NOSYSTEM': '1'}
        )
        env.start()
        self.addCleanup(env.stop)
        fake = mock.patch.dict(scan_unit.HARNESSES, {'pi': lambda: Pi([sys.executable, str(stub)])})
        fake.start()
        self.addCleanup(fake.stop)

        # origin: `main` at one commit; the folder is cloned from it, then origin moves on.
        self.origin = os.path.join(self.tmp, 'origin.git')
        seed = os.path.join(self.tmp, 'seed')
        _git(self.tmp, 'init', '-q', '--bare', '-b', 'main', self.origin)
        _git(self.tmp, 'clone', '-q', self.origin, seed)
        Path(seed, 'README.md').write_text('readme\n')
        Path(seed, 'notes.txt').write_text('notes\n')
        _git(seed, 'checkout', '-q', '-b', 'main')
        _git(seed, 'add', '-A')
        _git(seed, 'commit', '-q', '-m', 'first')
        _git(seed, 'push', '-q', 'origin', 'main')
        self.repo = os.path.join(self.tmp, 'folder')
        _git(self.tmp, 'clone', '-q', self.origin, self.repo)
        Path(seed, 'README.md').write_text('readme\nmoved on upstream\n')
        _git(seed, 'commit', '-q', '-am', 'second')
        _git(seed, 'push', '-q', 'origin', 'main')
        self.upstream = _git(seed, 'rev-parse', 'HEAD')

        self.cfg = config.Config(
            url='https://v', token='t' * 8, name='b',
            workspace_root=os.path.join(self.tmp, 'ws'),
        )  # fmt: skip
        self.spec = {
            'project_id': 4,
            'agent': {'model': 'fake', 'provider': 'openrouter', 'effort': ''},
            'login': {'provider': 'openrouter', 'key': 'sk-or-x'},
            'folder': self.repo, 'github_repo': '', 'default_branch': '', 'github_token': '',
        }  # fmt: skip

    def work_in_progress(self):
        """A feature branch one commit ahead, a stash, a staged edit, an unstaged edit and
        an untracked file."""
        _git(self.repo, 'checkout', '-q', '-b', 'feature/wip')
        Path(self.repo, 'feature.txt').write_text('feature\n')
        _git(self.repo, 'add', '-A')
        _git(self.repo, 'commit', '-q', '-m', 'on the branch')
        Path(self.repo, 'notes.txt').write_text('notes\nput away\n')
        _git(self.repo, 'stash', 'push', '-q', '-m', 'put away')
        Path(self.repo, 'feature.txt').write_text('feature\nstaged\n')
        _git(self.repo, 'add', 'feature.txt')
        Path(self.repo, 'notes.txt').write_text('notes\nnot committed\n')
        Path(self.repo, 'untracked.txt').write_text('new, not added\n')

    def scan(self, local=True) -> dict:
        self.client = FakeClient(self.spec)
        with mock.patch.object(scan_unit.sandbox, 'ON_BOX', False):
            return scan_unit.run(self.cfg, self.client, {'work_id': 9}, None, local=local)

    def started(self) -> dict:
        return json.loads(self.seen.read_text())


class ScanningThePersonsOwnFolder(_Folder):
    def test_nothing_under_the_folder_changes_not_even_inside_dot_git(self):
        self.work_in_progress()
        view, files = _git_view(self.repo), _files(self.repo)

        payload = self.scan()

        self.assertTrue(payload['ok'], payload)
        self.assertEqual(self.client.results, [payload])
        self.assertEqual(payload['detail']['system_md'], FOUND)
        self.assertEqual(_files(self.repo), files)
        self.assertEqual(_git_view(self.repo), view)
        # origin's newer commit was never fetched into the folder.
        missing = subprocess.run(
            ['git', '-C', self.repo, 'cat-file', '-e', self.upstream], capture_output=True
        )
        self.assertNotEqual(missing.returncode, 0)

    def test_the_only_git_commands_it_runs_in_the_folder_are_two_that_read(self):
        self.work_in_progress()
        ran, real = [], scan_unit.executor_git._git

        def spy(root, args, timeout, **kw):
            ran.append([a for a in args if not a.startswith('--')][0])
            return real(root, args, timeout, **kw)

        with mock.patch.object(scan_unit.executor_git, '_git', side_effect=spy):
            self.assertTrue(self.scan()['ok'])
        self.assertEqual(ran, ['rev-parse', 'status'])

    def test_uncommitted_work_is_recorded_as_a_dirty_revision(self):
        self.work_in_progress()
        head = _git(self.repo, 'rev-parse', 'HEAD')
        self.assertEqual(self.scan()['commit'], f'{head[:58]}-dirty')

    def test_a_clean_folder_is_recorded_as_the_commit_it_is_on(self):
        _git(self.repo, 'checkout', '-q', '-b', 'feature/clean')
        head = _git(self.repo, 'rev-parse', 'HEAD')
        self.assertEqual(self.scan()['commit'], head)
        self.assertEqual(_git(self.repo, 'symbolic-ref', '--short', 'HEAD'), 'feature/clean')

    def test_the_model_runs_in_the_folder_with_read_tools_only(self):
        self.assertTrue(self.scan()['ok'])
        started = self.started()
        self.assertEqual(started['cwd'], self.repo)
        argv = started['argv']
        self.assertEqual(argv[argv.index('--tools') + 1], 'read,ls,find,grep')

    def test_what_the_worker_reports_names_tools_and_never_what_they_read(self):
        self.assertTrue(self.scan()['ok'])
        steps = [f for f in self.client.frames if f.get('event') == 'step']
        self.assertIn({'event': 'step', 'kind': 'tool_call', 'name': 'read'}, steps)
        self.assertNotIn('hello', json.dumps(self.client.frames))

    def test_an_answer_with_no_block_fails_and_says_why(self):
        self.says.write_text('I looked around.')
        payload = self.scan()
        self.assertEqual(
            payload, {'ok': False, 'error': scan_unit.UNREADABLE, 'error_kind': 'scan_failed'}
        )

    def test_no_model_never_runs_one(self):
        self.spec['agent']['model'] = ''
        payload = self.scan()
        self.assertEqual(payload['error'], scan_unit.NO_MODEL)
        self.assertFalse(self.seen.exists())

    def test_a_folder_that_is_gone_fails_by_name(self):
        self.spec['folder'] = os.path.join(self.tmp, 'nowhere')
        self.assertIn('There is no folder at', self.scan()['error'])


class ScanningOnAWorker(_Folder):
    """Off the person's computer the code is the project's reference clone, brought to the
    default branch's newest commit."""

    def test_the_reference_clone_is_what_is_read_at_the_default_branch_head(self):
        self.spec.update(folder='', github_repo='acme/app', default_branch='main')
        from host_agent import executor_git

        with mock.patch.object(scan_unit.units, '_remote', return_value=self.origin), \
             mock.patch.object(executor_git, 'SYNC_PROTOCOLS', ('file',)), \
             mock.patch.object(scan_unit.agent_unit, '_image'):  # fmt: skip
            payload = self.scan(local=False)
        self.assertTrue(payload['ok'], payload)
        self.assertEqual(payload['commit'], self.upstream)
        ref = Path(self.cfg.workspace_root, 'projects', '4', 'ref')
        self.assertEqual(self.started()['cwd'], str(ref))
        self.assertEqual(_git(self.repo, 'rev-parse', 'HEAD') == self.upstream, False)


class TheWorkerLoop(unittest.TestCase):
    """A scan runs on the worker itself, beside whatever fills its slots, one at a time."""

    def test_a_claimed_scan_runs_here_and_a_second_is_not_asked_for_meanwhile(self):
        from host_agent.main import Agent

        asked, ran, release = [], [], threading.Event()

        class Client:
            def next_work(self, kinds):
                asked.append(list(kinds))
                if 'rulebook_scan' in kinds:
                    return {'work_id': 5, 'kind': 'rulebook_scan', 'project_id': 4}
                return None

        def run(cfg, client, work, runtime, local=False):
            ran.append((work['work_id'], local))
            release.wait(10)

        root = tempfile.mkdtemp(prefix='varic-scan-loop-')
        self.addCleanup(shutil.rmtree, root, ignore_errors=True)
        cfg = config.Config(url='https://v', token='t' * 8, name='b', workspace_root=root,
                            kinds=('setup', 'rulebook_scan'), min_free_gb=0)  # fmt: skip
        agent = Agent(cfg, client=Client(), local=True)
        agent.settings = {'enabled': True, 'work_kinds': list(cfg.kinds), 'max_concurrent': 1}
        self.addCleanup(release.set)
        with mock.patch.object(scan_unit, 'run', side_effect=run):
            self.assertTrue(agent.tick())
            for _ in range(100):
                if ran:
                    break
                time.sleep(0.02)
            self.assertEqual(ran, [(5, True)])
            self.assertFalse(agent.tick())
        self.assertIn('rulebook_scan', asked[0])
        self.assertNotIn('rulebook_scan', asked[1])
        self.assertIn('setup', asked[1])  # the scan took no slot


if __name__ == '__main__':
    unittest.main()
