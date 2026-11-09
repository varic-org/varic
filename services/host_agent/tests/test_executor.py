"""Run: PYTHONPATH=services python -m unittest host_agent.tests.test_executor -v"""

import os
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))

from host_agent import executor, executor_git


def _git(cwd, *args):
    env = {**os.environ, 'GIT_CONFIG_GLOBAL': '/dev/null', 'GIT_CONFIG_NOSYSTEM': '1'}
    subprocess.run(
        ['git', '-c', 'user.name=t', '-c', 'user.email=t@t', *args],
        cwd=cwd,
        env=env,
        check=True,
        capture_output=True,
    )


class ExecutorTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.mkdtemp()
        origin = Path(cls.tmp, 'origin')
        origin.mkdir()
        _git(origin, 'init', '-q', '-b', 'main')
        (origin / 'src').mkdir()
        (origin / 'src' / 'app.py').write_text('def hello():\n    return "hi"\n')
        (origin / 'big.txt').write_text('x' * (80 * 1024))
        os.symlink('/etc/passwd', origin / 'leak.txt')
        _git(origin, 'add', '-A')
        _git(origin, 'commit', '-q', '-m', 'first')
        _git(origin, 'checkout', '-q', '-b', 'feature')
        (origin / 'src' / 'new.py').write_text('NEW = 1\n')
        _git(origin, 'add', '-A')
        _git(origin, 'commit', '-q', '-m', 'feature work')
        _git(origin, 'checkout', '-q', 'main')
        cls.root = Path(cls.tmp, 'ws', 'projects', '7', 'ref')
        cls.root.parent.mkdir(parents=True)
        _git(cls.tmp, 'clone', '-q', str(origin), str(cls.root))

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def run_op(self, op, args=None, **kw):
        kw.setdefault('assigned', {7})
        return executor.execute(
            op,
            {'project_id': 7, **(args or {})},
            root_resolver=executor.ref_root(Path(self.tmp, 'ws')),
            **kw,
        )

    def test_reads_a_file(self):
        res = self.run_op('read', {'path': 'src/app.py'})
        self.assertTrue(res['ok'], res)
        self.assertIn('def hello', res['data']['text'])
        self.assertEqual(res['data']['outcome'], 'ok')

    def test_refuses_traversal_out_of_the_clone(self):
        for path in ('../../etc/passwd', '/etc/passwd', '.git/config'):
            res = self.run_op('read', {'path': path})
            self.assertFalse(res['ok'], path)
            self.assertEqual(res['error']['code'], 'jail')
            self.assertNotIn('root:', str(res))

    def test_refuses_a_committed_symlink_to_outside(self):
        for op in ('read', 'exists'):
            res = self.run_op(op, {'path': 'leak.txt'})
            self.assertFalse(res['ok'], op)
            self.assertEqual(res['error']['code'], 'jail')

    def test_refuses_a_missing_branch_instead_of_substituting(self):
        with mock.patch.object(executor_git, 'SYNC_PROTOCOLS', ('file',)):
            res = self.run_op('sync', {'ref': 'no-such-branch'})
            self.assertFalse(res['ok'])
            self.assertEqual(res['error']['code'], 'notfound')
            self.assertIn('no-such-branch', res['error']['msg'])
            ok = self.run_op('sync', {'ref': 'feature'})
        self.assertTrue(ok['ok'], ok)
        self.assertEqual(self.run_op('head')['data']['sha'], ok['data']['sha'])
        self.assertTrue(self.run_op('exists', {'path': 'src/new.py'})['data']['exists'])

    def test_refuses_option_shaped_refs(self):
        for ref in ('--upload-pack=touch /tmp/x', '-n', 'a..b', 'main;rm'):
            res = self.run_op('git_diff_stat', {'a': ref, 'b': 'HEAD'})
            self.assertEqual(res['error']['code'], 'invalid', ref)

    def test_changes_refuses_option_shaped_refs_and_takes_a_path_as_a_path(self):
        for ref in ('--output=/tmp/x', '-n', 'a..b', 'main...feature', 'main;rm'):
            for args in ({'base': ref, 'head': 'main'}, {'base': 'main', 'head': ref}):
                self.assertEqual(self.run_op('git_changes', args)['error']['code'], 'invalid', ref)
        out = Path(self.tmp, 'written-by-git')
        res = self.run_op(
            'git_changes', {'base': 'main', 'head': 'feature', 'path': f'--output={out}'}
        )
        self.assertEqual((res['ok'], res['data']['patch']), (True, ''))
        self.assertFalse(out.exists())
        res = self.run_op('git_changes', {'base': 'main', 'head': 'feature', 'path': '../x'})
        self.assertEqual(res['error']['code'], 'jail')

    def test_changes_between_two_branches_one_of_them_only_on_origin(self):
        res = self.run_op('git_changes', {'base': 'main', 'head': 'feature'})
        self.assertTrue(res['ok'], res)
        data = res['data']
        self.assertEqual(
            data['files'],
            [
                {
                    'path': 'src/new.py',
                    'old_path': '',
                    'status': 'added',
                    'additions': 1,
                    'deletions': 0,
                    'binary': False,
                }
            ],
        )
        self.assertEqual(
            (data['additions'], data['deletions'], data['files_truncated'], data['files_total']),
            (1, 0, False, 1),
        )
        self.assertRegex(data['head_sha'], '^[0-9a-f]{40}$')
        one = self.run_op('git_changes', {'base': 'main', 'head': 'feature', 'path': 'src/new.py'})
        self.assertIn('+NEW = 1', one['data']['patch'])
        self.assertFalse(one['data']['truncated'])
        gone = self.run_op('git_changes', {'base': 'main', 'head': 'no-such-branch'})
        self.assertEqual((gone['ok'], gone['data']['head_sha']), (True, ''))
        self.assertNotIn('files', gone['data'])

    def test_truncates_with_a_note(self):
        res = self.run_op('read', {'path': 'big.txt'})
        self.assertTrue(res['ok'])
        self.assertEqual(res['data']['outcome'], 'truncated')
        self.assertIn('[truncated:', res['data']['text'])

    def test_a_hung_op_returns_timeout(self):
        with mock.patch.object(executor, '_read', side_effect=lambda *a: time.sleep(2)):
            started = time.monotonic()
            res = self.run_op('read', {'path': 'src/app.py'}, deadline_ms=200)
        self.assertLess(time.monotonic() - started, 1.5)
        self.assertEqual(res['error']['code'], 'timeout')

    def test_a_project_not_assigned_to_this_box_is_refused(self):
        res = self.run_op('read', {'path': 'src/app.py'}, assigned={8})
        self.assertFalse(res['ok'])
        self.assertEqual(res['error']['code'], 'unassigned')

    def test_unknown_op_is_refused(self):
        self.assertEqual(self.run_op('edit', {'path': 'x'})['error']['code'], 'invalid')

    def test_git_ops_answer(self):
        log = self.run_op('git_log', {'path': 'src/app.py'})
        self.assertIn('first', log['data']['text'])
        show = self.run_op('git_show', {'rev': 'HEAD', 'path': 'src/app.py'})
        self.assertIn('def hello', show['data']['text'])
        blame = self.run_op('git_blame', {'path': 'src/app.py', 'start': 1, 'end': 1})
        self.assertIn('def hello', blame['data']['text'])

    def test_branches_lists_local_and_origin_branches_once_without_head(self):
        _git(self.root, 'branch', '-q', 'local-only')
        self.addCleanup(_git, self.root, 'branch', '-q', '-D', 'local-only')
        res = self.run_op('git_branches')
        self.assertTrue(res['ok'], res)
        self.assertEqual(sorted(res['data']['branches']), ['feature', 'local-only', 'main'])

    def test_branches_keep_the_most_recently_committed_when_capped(self):
        env = {**os.environ, 'GIT_COMMITTER_DATE': '2099-01-01T00:00:00Z'}
        sha = subprocess.run(
            ['git', '-c', 'user.name=t', '-c', 'user.email=t@t', 'commit-tree', 'HEAD^{tree}',
             '-p', 'HEAD', '-m', 'fresh'],
            cwd=self.root, env=env, check=True, capture_output=True, text=True,
        ).stdout.strip()  # fmt: skip
        _git(self.root, 'update-ref', 'refs/heads/fresh', sha)
        self.addCleanup(_git, self.root, 'update-ref', '-d', 'refs/heads/fresh')
        with mock.patch.object(executor_git, 'MAX_BRANCHES', 1):
            res = self.run_op('git_branches')
        self.assertEqual(res['data']['branches'], ['fresh'])

    def test_grep_tree_and_list_dir_answer_in_local_chat_wording(self):
        self.assertIn(
            'src/app.py:1:', self.run_op('grep', {'pattern': 'def hello'})['data']['text']
        )
        self.assertIn('app.py', self.run_op('tree', {'path': 'src'})['data']['text'])
        self.assertEqual(self.run_op('list_dir', {'path': 'src'})['data']['entries'], ['app.py'])

    def test_batch_answers_each_item(self):
        res = self.run_op(
            'batch',
            {
                'items': [
                    {'op': 'read', 'args': {'path': 'src/app.py'}},
                    {'op': 'read', 'args': {'path': '../../etc/passwd'}},
                ]
            },
        )
        self.assertTrue(res['ok'])
        self.assertEqual([r['ok'] for r in res['data']['results']], [True, False])

    def test_each_op_writes_one_audit_line_without_contents(self):
        with self.assertLogs('varic.host_agent.audit', 'INFO') as logs:
            self.run_op('read', {'path': 'src/app.py'})
        self.assertEqual(len(logs.output), 1)
        self.assertIn('op=read', logs.output[0])
        self.assertIn('outcome=ok', logs.output[0])
        self.assertNotIn('hello', logs.output[0])


if __name__ == '__main__':
    unittest.main()
