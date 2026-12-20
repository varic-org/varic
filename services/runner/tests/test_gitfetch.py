"""The runner fetches with the project's token: a worker has no GitHub login of its own.
Against a real git server that refuses anyone without the token.

    cd services && python3 -m unittest runner.tests.test_gitfetch -v
"""

import base64
import http.server
import os
import shutil
import subprocess
import tempfile
import threading
import unittest
from unittest import mock

import runner.main as rm
from runner import attach, scan

TOKEN = 'the-projects-own-token'
ALLOWED = 'Basic ' + base64.b64encode(f'x-access-token:{TOKEN}'.encode()).decode()
BRANCH = 'runner/feat/math-s1'


class LoginGit(http.server.BaseHTTPRequestHandler):
    """`git http-backend` behind a login."""

    root = ''

    def do_GET(self):
        if self.headers.get('Authorization') != ALLOWED:
            self.send_response(401)
            self.send_header('WWW-Authenticate', 'Basic realm="git"')
            self.send_header('Content-Length', '0')
            self.end_headers()
            return
        path, _, query = self.path.partition('?')
        body = self.rfile.read(int(self.headers.get('Content-Length') or 0))
        answer = subprocess.run(
            ['git', 'http-backend'],
            input=body,
            capture_output=True,
            env={
                'PATH': os.environ['PATH'],
                'GIT_PROJECT_ROOT': self.root,
                'GIT_HTTP_EXPORT_ALL': '1',
                'PATH_INFO': path,
                'QUERY_STRING': query,
                'REQUEST_METHOD': self.command,
                'CONTENT_TYPE': self.headers.get('Content-Type') or '',
                'CONTENT_LENGTH': str(len(body)),
                'HTTP_CONTENT_ENCODING': self.headers.get('Content-Encoding') or '',
                'GIT_PROTOCOL': self.headers.get('Git-Protocol') or '',
            },
        ).stdout
        head, _, rest = answer.partition(b'\r\n\r\n')
        self.send_response(200)
        for line in head.decode().splitlines():
            name, _, value = line.partition(': ')
            self.send_header(name, value)
        self.send_header('Content-Length', str(len(rest)))
        self.end_headers()
        self.wfile.write(rest)

    do_POST = do_GET

    def log_message(self, *args):
        pass


class FetchWithProjectTokenTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix='varic-gitfetch-')
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)
        # No login on this machine may answer for the token.
        scratch = os.path.join(self.tmp, 'scratch')
        os.mkdir(scratch)
        env = {
            'GIT_CONFIG_GLOBAL': os.devnull,
            'GIT_CONFIG_NOSYSTEM': '1',
            'GIT_TERMINAL_PROMPT': '0',
            'GIT_ASKPASS': 'false',
            'TMPDIR': scratch,
        }
        for patch in (
            mock.patch.dict(os.environ, env),
            mock.patch.object(tempfile, 'tempdir', scratch),
        ):
            patch.start()
            self.addCleanup(patch.stop)
        self.scratch = scratch
        self.bare = os.path.join(self.tmp, 'web.git')
        self.git(self.tmp, 'init', '-q', '--bare', '-b', 'main', self.bare)
        self.person = os.path.join(self.tmp, 'person')
        self.git(self.tmp, 'clone', '-q', self.bare, self.person)
        self.first = self.push('main', 'one')
        # The runner's clone was made earlier, from the same server.
        self.clone = os.path.join(self.tmp, 'clone')
        self.git(self.tmp, 'clone', '-q', self.bare, self.clone)
        handler = type('Handler', (LoginGit,), {'root': self.tmp})
        server = http.server.ThreadingHTTPServer(('127.0.0.1', 0), handler)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        url = f'http://127.0.0.1:{server.server_address[1]}/web.git'
        self.git(self.clone, 'remote', 'set-url', 'origin', url)
        here = os.getcwd()
        os.chdir(self.clone)
        self.addCleanup(os.chdir, here)

    def git(self, cwd, *args):
        who = ['-c', 'user.name=t', '-c', 'user.email=t@t.t']
        done = subprocess.run(['git', *who, *args], cwd=cwd, capture_output=True, text=True)
        self.assertEqual(done.returncode, 0, done.stderr)
        return done.stdout.strip()

    def push(self, branch, text):
        """Someone else pushes a commit to `branch`; returns it."""
        self.git(self.person, 'checkout', '-q', '-B', branch)
        self.git(self.person, 'commit', '-q', '--allow-empty', '-m', text)
        self.git(self.person, 'push', '-q', 'origin', branch)
        return self.git(self.person, 'rev-parse', 'HEAD')

    def attach(self, name='wt', token=TOKEN, branch=BRANCH, owned=False):
        path = os.path.join(self.tmp, name)
        made, refused = attach.attach_worktree(
            branch=branch,
            worktree_path=path,
            user_owned_branch=owned,
            use_base_branch=True,
            is_local_delivery=False,
            fork_base='main',
            cred_default_branch='main',
            github_token=token,
        )
        return made, refused, path

    def test_a_second_ticket_builds_on_the_first_ones_pushed_work(self):
        work = self.push(BRANCH, 'ticket one')
        made, _, path = self.attach()
        self.assertEqual(made.returncode, 0, made.stderr)
        self.assertEqual(self.git(path, 'rev-parse', 'HEAD'), work)

    def test_a_new_workstream_starts_from_the_branch_as_it_is_now(self):
        moved = self.push('main', 'two')
        made, _, path = self.attach()
        self.assertEqual(made.returncode, 0, made.stderr)
        self.assertEqual(self.git(path, 'rev-parse', 'HEAD'), moved)

    def test_a_persons_own_branch_is_found(self):
        mine = self.push('feat/mine', 'mine')
        made, refused, path = self.attach(branch='feat/mine', owned=True)
        self.assertIsNone(refused)
        self.assertEqual(self.git(path, 'rev-parse', 'HEAD'), mine)

    def test_sync_rebases_onto_the_target_as_it_is_now(self):
        moved = self.push('main', 'two')
        with mock.patch.object(rm, 'LOCAL_REPO', ''):
            target = rm._resolve_default_target(self.clone, 'main', TOKEN)
        self.assertEqual(self.git(self.clone, 'rev-parse', target), moved)

    def test_a_scan_reads_the_branch_as_it_is_now(self):
        moved = self.push('main', 'two')
        with mock.patch.multiple(rm, LOCAL_REPO='', REPO_ROOT=self.clone):
            self.assertEqual(scan._scan_baseline('main', TOKEN), moved)

    def test_the_token_is_the_only_login_asked_and_is_left_nowhere(self):
        work = self.push(BRANCH, 'ticket one')
        stale = '!f() { echo username=someone; echo password=else; }; f'
        self.git(self.clone, 'config', 'credential.helper', stale)
        made, _, path = self.attach()
        self.assertEqual(self.git(path, 'rev-parse', 'HEAD'), work, made.stderr)
        with open(os.path.join(self.clone, '.git', 'config')) as f:
            self.assertNotIn(TOKEN, f.read())
        self.assertEqual(os.listdir(self.scratch), [])

    def test_without_a_token_gits_own_setup_answers(self):
        work = self.push(BRANCH, 'ticket one')
        own = f'!f() {{ echo username=x-access-token; echo password={TOKEN}; }}; f'
        self.git(self.clone, 'config', 'credential.helper', own)
        _, _, path = self.attach(token='')
        self.assertEqual(self.git(path, 'rev-parse', 'HEAD'), work)


if __name__ == '__main__':
    unittest.main()
