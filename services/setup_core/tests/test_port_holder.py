"""A taken port names its holder in full, and when the holder is this project's own container
from an earlier run it says so -- reuse it, do not switch to someone else's database (R439 §3).
The compose project name is the same on every run, so that container IS found again.

Run: PYTHONPATH=services python -m unittest setup_core.tests.test_port_holder -v
"""

import json
import unittest

from setup_core.container_argv import compose_project_name
from setup_core.dbdetect import facts_block
from setup_core.diagnose import diagnose
from setup_core.tests.test_diagnose import PORT_DOCKER, probe_with

LSOF_LONG = """\
COMMAND              PID    USER   FD   TYPE             DEVICE SIZE/OFF NODE NAME
com.docker.backend  4411 ashwani  211u  IPv6 0x5d1c2b8a07cbd3f1      0t0  TCP *:5432 (LISTEN)
"""
NAME = compose_project_name('/Users/me/shop', 7)


WARNING = (
    'WARNING: Error loading config file: open /Users/zz/.docker/config.json: '
    'operation not permitted\n'
)
REDIS = PORT_DOCKER.replace('5432', '6379')
UP = ['docker', 'compose', 'up', '-d']


def held(name, label='', *labels) -> str:
    """One container as `docker ps --format '{{json .}}'` prints it."""
    own = [f'com.docker.compose.project={label}'] if label else []
    return json.dumps({'ID': 'a' * 12, 'Names': name, 'Labels': ','.join([*own, *labels])})


def held_by(name, label='', *labels):
    return probe_with({'docker ps': f'{WARNING}{held(name, label, *labels)}\n'})


class PortHolderTest(unittest.TestCase):
    def test_the_process_name_is_not_cut(self):
        named = LSOF_LONG.replace('com.docker.backend', 'a-very-long-server-name')
        d = diagnose(['x'], 1, PORT_DOCKER, probe_with({'lsof -nP +c 0': named}))
        self.assertIn('taken by a-very-long-server-name (pid 4411)', d['message'])

    def test_dockers_own_proxy_is_not_called_a_host_process(self):
        d = diagnose(['x'], 1, PORT_DOCKER, probe_with({'lsof -nP +c 0': LSOF_LONG}))
        self.assertTrue(
            d['message'].startswith('Port 5432 is taken by something varic could not name.')
        )

    def test_this_projects_own_container_from_an_earlier_run_is_named_as_reusable(self):
        d = diagnose(UP, 1, PORT_DOCKER, held_by(f'{NAME}-db-1', NAME), project=NAME)
        self.assertIn(f'container {NAME}-db-1', d['message'])
        self.assertIn('this project’s own container from an earlier run', d['message'])
        self.assertIn('reuse', d['action'])

    def test_someone_elses_container_is_named_in_full_and_never_to_be_stopped(self):
        d = diagnose(UP, 1, PORT_DOCKER, held_by('acme-postgres-long-name-1', 'acme'), project=NAME)
        self.assertEqual(
            d['message'],
            'Port 5432 is taken by container acme-postgres-long-name-1, which is not this project’s.',
        )
        self.assertIn("move THIS project's port", d['action'])
        self.assertIn('never stop', d['action'])

    def test_a_name_that_only_starts_like_this_project_is_not_its_own(self):
        for name, label in (
            (f'{NAME}-api-9-redis-1', f'{NAME}-api-9'),
            (f'{NAME}-redis-1', ''),
        ):
            d = diagnose(UP, 1, REDIS, held_by(name, label), project=NAME)
            self.assertIn('which is not this project’s', d['message'], name)
            self.assertNotIn('stop it first', d['action'])

    def test_a_label_cannot_make_another_projects_container_this_projects_own(self):
        forged = f'zz=x\n{NAME}-redis-1\t{NAME}'
        for labels in ((forged,), (f'zz=1,com.docker.compose.project={NAME}',)):
            probe = held_by('other-shop-redis-1', 'other-shop', *labels)
            d = diagnose(UP, 1, REDIS, probe, project=NAME)
            self.assertIn('other-shop-redis-1, which is not this project’s', d['message'])
            self.assertNotIn('stop it first', d['action'])

    def test_a_line_the_cli_printed_is_never_a_containers_name(self):
        # The real run: the sandbox hid ~/.docker/config.json, docker said so on stderr, and
        # the port was the Mac's own redis -- no container at all.
        lsof = LSOF_LONG.replace('com.docker.backend', 'redis-server').replace('5432', '6379')
        for noise in (
            WARNING,
            'WARNING\nerror\ntime="x"\n',
            'zz-looks-like-a-name\n',
            'zz-name\tvaric-shop-7\n',
            '{"Names": "zz-cut\n',
        ):
            probe = probe_with({'docker ps': noise, 'lsof -nP +c 0': lsof})
            d = diagnose(UP, 1, REDIS, probe, project=NAME)
            self.assertTrue(
                d['message'].startswith(
                    'Port 6379 is taken by redis-server (pid 4411) on this machine, not a '
                    'container; varic cannot tell whose it is.'
                ),
                d['message'],
            )
            self.assertIn("move this project's ports to exactly those", d['action'])
            self.assertIn('never stop what holds them', d['action'])

    def test_a_service_this_run_started_is_called_this_runs_own(self):
        lsof = LSOF_LONG.replace('com.docker.backend', 'node').replace('5432', '6379')
        probe = probe_with({'lsof -nP +c 0': lsof})
        d = diagnose(['npm', 'run', 'dev'], 1, REDIS, probe, project=NAME, own=[4411])
        self.assertEqual(
            d['message'], 'Port 6379 is taken by node (pid 4411) -- a service this run started.'
        )
        self.assertIn('stop_service', d['action'])

    def test_the_port_is_read_only_where_the_error_carries_it(self):
        stamped = (
            '2026-10-04T10:22:31Z Bind for 0.0.0.0:5432 failed: port is already allocated '
            '(took 00:00:03)\n'
        )
        self.assertIn('Port 5432 ', diagnose(UP, 1, stamped, probe_with({}))['message'])
        published = ['docker', 'run', '-p', '15432:5432', 'postgres']
        d = diagnose(published, 1, 'port is already allocated\n', probe_with({}))
        self.assertIn('Port 15432 ', d['message'])
        bare = diagnose(['zz', '--at', '10:22:31'], 1, 'port is already in use\n', probe_with({}))
        self.assertEqual(bare['message'], 'A port it needs is taken by something else.')


class ComposeNameTest(unittest.TestCase):
    def test_the_same_project_gets_the_same_name_every_run(self):
        self.assertEqual(NAME, compose_project_name('/Users/me/shop', 7))
        self.assertEqual(NAME, 'varic-shop-7')
        self.assertNotEqual(NAME, compose_project_name('/Users/me/shop', 8))
        self.assertEqual(compose_project_name('/r/x'), compose_project_name('/r/x'))


class OwnDatabaseFirstTest(unittest.TestCase):
    def test_the_agent_is_told_not_to_pivot_to_the_owners_database(self):
        block = facts_block(
            {
                'engine': 'postgres',
                'host': 'localhost',
                'port': 5432,
                'service': 'db',
                'local': True,
                'source': 'docker-compose.yml',
                'migrate': [],
                'seed': [],
            }
        )
        self.assertIn('never switch to a database that was already running', block)


if __name__ == '__main__':
    unittest.main()
