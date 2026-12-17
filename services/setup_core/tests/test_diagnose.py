"""A failed step's cause, named in plain words (R439 §5): out of disk (free vs needed), port in
use (and by what), container runtime not running, wrong runtime version. Fixtures are real
stderr, the owner's Docker overlay I/O error among them.

Run: PYTHONPATH=services python -m unittest setup_core.tests.test_diagnose -v
"""

from __future__ import annotations

import unittest

from setup_core.diagnose import diagnose

OVERLAY_IO = """\
[+] Building 41.2s (9/14)
 => [backend 4/8] RUN pip install -r requirements.txt                        38.1s
------
 > [backend 5/8] COPY . /app:
------
failed to solve: failed to compute cache key: failed to copy: write /var/lib/docker/overlay2/\
q3k1v7z0b2m8/merged/app/static/admin/js/vendor/jquery/jquery.js: input/output error
"""

OVERLAY_MKDIR = (
    'Error response from daemon: mkdir /var/lib/docker/overlay2/'
    '1c9e8e0b6c5e0f1d9c0f-init: input/output error\n'
)

ENOSPC_NPM = """\
npm ERR! code ENOSPC
npm ERR! syscall write
npm ERR! errno -28
npm ERR! nospc ENOSPC: no space left on device, write
npm ERR! nospc There appears to be insufficient space on your system to finish.
npm ERR! nospc Clear up some disk space and try again.
"""

DOCKER_DF = """\
TYPE            TOTAL     ACTIVE    SIZE      RECLAIMABLE
Images          23        4         41.63GB   33.12GB (79%)
Containers      6         1         1.2GB     1.1GB (91%)
Local Volumes   11        3         9.8GB     6.4GB (65%)
Build Cache     187       0         5.37GB    5.37GB
"""

DF_K = """\
Filesystem     1024-blocks      Used Available Capacity iused      ifree %iused  Mounted on
/dev/disk3s5     482797652 479913224   1843712   100% 2114851 18437120   10%   /System/Volumes/Data
"""

PORT_DOCKER = (
    'Error response from daemon: driver failed programming external connectivity on endpoint '
    'app-db-1 (8f1c...): Bind for 0.0.0.0:5432 failed: port is already allocated\n'
)
PORT_NODE = """\
node:events:497
      throw er; // Unhandled 'error' event
      ^

Error: listen EADDRINUSE: address already in use :::3000
    at Server.setupListenHandle [as _listen2] (node:net:1872:16)
"""
PORT_DJANGO = 'Error: That port is already in use.\n'
PORT_GO = 'listen tcp 0.0.0.0:8000: bind: address already in use\n'

LSOF = """\
COMMAND   PID    USER   FD   TYPE             DEVICE SIZE/OFF NODE NAME
postgres  812 ashwani    7u  IPv6 0x5d1c2b8a07cbd3f1      0t0  TCP *:5432 (LISTEN)
"""

DAEMON_DOWN = (
    'Cannot connect to the Docker daemon at unix:///Users/ashwani/.docker/run/docker.sock. '
    'Is the docker daemon running?\n'
)
DAEMON_CONNECT = (
    'error during connect: Get "http://%2F%2F.%2Fpipe%2FdockerDesktopLinuxEngine/v1.46/'
    'containers/json": open //./pipe/dockerDesktopLinuxEngine: The system cannot find the file '
    'specified.\n'
)

ENGINE_NPM = (
    'npm ERR! code EBADENGINE\nnpm ERR! engine Unsupported engine\n'
    'npm ERR! engine Not compatible with your version of node/npm: next@15.1.0\n'
    'npm ERR! notsup Not compatible with your version of node/npm: next@15.1.0\n'
    'npm ERR! notsup Required: {"node":"^18.18.0 || ^19.8.0 || >= 20.0.0"}\n'
    'npm ERR! notsup Actual:   {"npm":"8.19.4","node":"v16.20.2"}\n'
)
ENGINE_YARN = (
    'error next@15.1.0: The engine "node" is incompatible with this module. Expected version '
    '"^18.18.0 || ^19.8.0 || >= 20.0.0". Got "16.20.2"\n'
    'error Found incompatible module.\n'
)
ENGINE_PNPM = """\
 ERR_PNPM_UNSUPPORTED_ENGINE  Unsupported environment (bad pnpm and/or Node.js version)

Your Node version is incompatible with "/Users/me/app".

Expected version: >=20.9.0
Got: v18.19.0
"""


def probe_with(answers: dict):
    calls: list = []

    def probe(argv):
        calls.append(argv)
        for head, out in answers.items():
            if ' '.join(argv).startswith(head):
                return out
        return ''

    probe.calls = calls
    return probe


class DiskFullTest(unittest.TestCase):
    def test_the_owners_overlay_io_error_is_dockers_disk_full_with_what_it_holds(self):
        probe = probe_with({'docker system df': DOCKER_DF})
        d = diagnose(['docker', 'compose', 'up', '--build'], 1, OVERLAY_IO, probe)
        self.assertEqual(d['cls'], 'disk_full')
        self.assertEqual(
            d['message'],
            "Out of disk space: Docker's disk is full -- 58.0 GB used, 46.0 GB of it reclaimable.",
        )
        self.assertIn('docker system prune', d['action'])

    def test_an_overlay_mkdir_io_error_is_disk_full_too(self):
        d = diagnose(['docker', 'compose', 'up'], 1, OVERLAY_MKDIR, probe_with({}))
        self.assertEqual(d['cls'], 'disk_full')
        self.assertIn('Out of disk space', d['message'])

    def test_enospc_names_free_space_and_the_step_that_needed_more(self):
        probe = probe_with({'df -k': DF_K})
        d = diagnose(['npm', 'ci'], 228, ENOSPC_NPM, probe)
        self.assertEqual(d['cls'], 'disk_full')
        self.assertEqual(
            d['message'],
            'Out of disk space: 1.8 GB free on /System/Volumes/Data, and `npm ci` needed more.',
        )

    def test_a_stated_need_is_quoted_as_needed(self):
        out = 'Error: not enough space: need 2.4 GB, no space left on device\n'
        d = diagnose(['pnpm', 'install'], 1, out, probe_with({'df -k': DF_K}))
        self.assertIn('1.8 GB free on /System/Volumes/Data, needs ~2.4 GB', d['message'])

    def test_the_disk_the_error_names_is_the_one_measured(self):
        """A cage's HOME is its own 1 GB tmpfs: `df .` measured the project's disk and said
        40 GB were free about a pip install that had filled HOME (ttyu, 2026-12-16)."""
        home = 'Filesystem 1K-blocks Used Available Use% Mounted on\ntmpfs 1048576 1048576 0 100% /tmp/home\n'
        out = "ERROR: Could not install packages due to an OSError: [Errno 28] No space left on device: '/tmp/home/.local/lib/x.so'\n"
        probe = probe_with({'df -k /tmp/home/.local/lib': home, 'df -k .': DF_K})
        d = diagnose(['pip3', 'install', '-r', 'requirements.txt'], 1, out, probe)
        self.assertEqual(d['cls'], 'disk_full')
        self.assertIn('0.0 GB free on /tmp/home', d['message'])


class PortInUseTest(unittest.TestCase):
    def test_each_spelling_names_the_port(self):
        for out, port in ((PORT_DOCKER, 5432), (PORT_NODE, 3000), (PORT_GO, 8000)):
            with self.subTest(port=port):
                d = diagnose(['x'], 1, out, probe_with({}))
                self.assertEqual(d['cls'], 'port_in_use')
                self.assertIn(f'Port {port} is taken', d['message'])

    def test_what_holds_it_is_named_when_visible(self):
        d = diagnose(['docker', 'compose', 'up'], 1, PORT_DOCKER, probe_with({'lsof': LSOF}))
        # `lsof +c 0`: the whole command name, never cut at nine characters.
        self.assertTrue(
            d['message'].startswith(
                'Port 5432 is taken by postgres (pid 812) on this machine, not a container; '
                'varic cannot tell whose it is.'
            ),
            d['message'],
        )

    def test_a_port_named_on_the_command_line_counts(self):
        d = diagnose(
            ['python', 'manage.py', 'runserver', '0.0.0.0:8000'], 1, PORT_DJANGO, probe_with({})
        )
        self.assertIn('Port 8000 is taken', d['message'])


class DaemonDownTest(unittest.TestCase):
    def test_docker_not_running_is_named_with_how_to_start_it(self):
        for out in (DAEMON_DOWN, DAEMON_CONNECT):
            with self.subTest(out=out[:30]):
                d = diagnose(['docker', 'compose', 'up'], 1, out, probe_with({}))
                self.assertEqual(d['cls'], 'daemon_down')
                self.assertEqual(d['message'], "Docker isn't running.")
                self.assertEqual(d['action'], 'open -a Docker')


class WrongRuntimeTest(unittest.TestCase):
    def test_each_package_manager_names_found_and_wanted(self):
        for out, found, want in (
            (ENGINE_NPM, '16.20.2', '^18.18.0 || ^19.8.0 || >= 20.0.0'),
            (ENGINE_YARN, '16.20.2', '^18.18.0 || ^19.8.0 || >= 20.0.0'),
            (ENGINE_PNPM, '18.19.0', '>=20.9.0'),
        ):
            with self.subTest(found=found):
                d = diagnose(['npm', 'ci'], 1, out, probe_with({}))
                self.assertEqual(d['cls'], 'wrong_runtime')
                self.assertEqual(
                    d['message'],
                    f'Node {found} found; project needs {want} (package.json engines).',
                )

    def test_a_missing_found_version_is_asked_of_node(self):
        out = 'error: Unsupported engine: wanted: {"node":">=22"}\n'
        d = diagnose(['npm', 'ci'], 1, out, probe_with({'node --version': 'v20.11.1\n'}))
        self.assertEqual(
            d['message'], 'Node 20.11.1 found; project needs >=22 (package.json engines).'
        )


class TheAgentMayLookItselfTest(unittest.TestCase):
    def test_df_runs_unasked(self):
        from setup_core.classify import classify
        from setup_core.vocab import RUN

        self.assertEqual(classify(['df', '-h'], repo_root='/r')[0], RUN)


class NothingToSayTest(unittest.TestCase):
    def test_an_ordinary_failure_is_not_diagnosed(self):
        self.assertIsNone(diagnose(['npm', 'test'], 1, 'FAIL src/app.test.ts\n', probe_with({})))

    def test_a_success_is_never_diagnosed(self):
        self.assertIsNone(diagnose(['docker', 'compose', 'up'], 0, DAEMON_DOWN, probe_with({})))


class KeychainTest(unittest.TestCase):
    """Docker's credential helper failing is named, so nobody logs out or restarts Docker."""

    OUT = (
        ' redis Pulling \n'
        'error getting credentials - err: exit status 1, out: `Keychain Error. (-67674)`\n'
    )

    def test_a_pull_the_keychain_failed_says_so_and_says_what_not_to_do(self):
        for argv in (['docker', 'compose', 'build'], ['docker', 'pull', 'redis:7']):
            with self.subTest(argv=argv):
                found = diagnose(argv, 1, self.OUT, lambda a: '', sandboxed=True)
                self.assertEqual(found['cls'], 'docker_keychain')
                self.assertIn('Keychain', found['message'])
                self.assertIn('do not log out of Docker', found['action'])

    def test_the_same_words_from_another_program_are_not_dockers(self):
        self.assertIsNone(diagnose(['npm', 'ci'], 1, self.OUT, lambda a: ''))


class ContainerNameTakenTest(unittest.TestCase):
    """A compose file's fixed container name that something else already has."""

    OUT = (
        'Error response from daemon: Conflict. The container name "/zz-search" is already in '
        'use by container "e0fd513222d5". You have to remove (or rename) that container to be '
        'able to reuse that name.\n'
    )

    def test_it_names_the_container_and_the_way_round_that_removes_nothing(self):
        found = diagnose(['docker', 'compose', 'up', '-d'], 1, self.OUT, lambda a: '')
        self.assertEqual(found['cls'], 'container_name_taken')
        self.assertIn('zz-search', found['message'])
        self.assertIn('container_name', found['action'])
        self.assertIn('do not remove', found['action'])
        # A second name taken after the first was moved is progress, not the same failure.
        self.assertEqual(found['key'], 'container_name_taken:zz-search')

    def test_every_other_taken_name_is_named_in_the_same_breath(self):
        def probe(argv):
            if argv[:3] == ['docker', 'compose', 'config']:
                return (
                    '{"services": {"a": {"container_name": "zz-search"}, '
                    '"b": {"container_name": "zz-vectors"}, "c": {"container_name": "zz-free"}, '
                    '"d": {}}}'
                )
            return 'zz-search\nzz-vectors\nzz-someone-elses\n'

        found = diagnose(['docker', 'compose', 'up', '-d'], 1, self.OUT, probe)
        self.assertIn('Also taken: zz-vectors.', found['message'])
        self.assertNotIn('zz-free', found['message'])
        self.assertIn('every taken one in the same edit', found['action'])


if __name__ == '__main__':
    unittest.main()
