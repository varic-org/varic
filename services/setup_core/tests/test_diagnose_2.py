"""One diagnosis for every port clash, with ports that are free (the second real run of a Django + compose project,
2026-10-04): setup was told about ONE taken port per failed start, picked the next one blind,
and was stopped after eight tries of whack-a-mole on a Mac with other projects' stacks up.

Pure functions over a fake probe: nothing here runs a command.

Run: PYTHONPATH=services python -m unittest setup_core.tests.test_diagnose_2 -v
"""

import json
import unittest

from setup_core.diagnose import _MAX_PORTS, diagnose

P = 'varic-shop-7'
UP = ['docker', 'compose', 'up', '-d']
WARNING = 'WARNING: Error loading config file: open /Users/zz/.docker/config.json: denied\n'


def bind(port) -> str:
    return f'Bind for 0.0.0.0:{port} failed: port is already allocated\n'


def container(name, project, *ports) -> str:
    published = ', '.join(f'0.0.0.0:{p}->{p}/tcp, :::{p}->{p}/tcp' for p in ports)
    labels = f'com.docker.compose.project={project}' if project else ''
    return json.dumps({'ID': 'a' * 12, 'Names': name, 'Labels': labels, 'Ports': published})


def lsof(*listeners) -> str:
    head = 'COMMAND PID USER FD TYPE DEVICE SIZE/OFF NODE NAME\n'
    return head + ''.join(
        f'{name} {4000 + i} zz 7u IPv4 0x1 0t0 TCP *:{port} (LISTEN)\n'
        for i, (name, port) in enumerate(listeners)
    )


def config(*ports) -> str:
    services = {f's{p}': {'ports': [{'published': str(p), 'target': p}]} for p in ports}
    services['zz-worker'] = {'image': 'zz'}
    return WARNING + json.dumps({'name': P, 'services': services}, indent=2)


class Machine:
    """A fake probe: what `docker ps`, `lsof` and `docker compose config` would print."""

    def __init__(self, containers=(), listeners=(), wanted=(), config_out=None):
        self.ps = WARNING + ''.join(c + '\n' for c in containers)
        self.holders = {p: c for c in containers for p in _published(c)}
        self.listeners = list(listeners)
        self.config = config(*wanted) if config_out is None else config_out
        self.asked: list = []

    def __call__(self, argv):
        self.asked.append(list(argv))
        line = ' '.join(argv)
        if line.startswith('docker ps --filter publish='):
            port = int(line.split('publish=')[1].split()[0])
            return self.holders.get(port, '')
        if line.startswith('docker ps'):
            return self.ps
        if line.startswith('docker compose'):
            return self.config
        if '-iTCP:' in line:
            port = int(line.split('-iTCP:')[1].split()[0])
            return lsof(*[x for x in self.listeners if x[1] == port])
        return lsof(*self.listeners)


def _published(row: str) -> list:
    return [int(p.split('->')[0].rsplit(':', 1)[1]) for p in json.loads(row)['Ports'].split(', ')][
        ::2
    ]


CROWDED = dict(
    containers=[
        container('other-shop-redis-1', 'other-shop', 6379),
        container('side-blog-db-1', 'side-blog', 5432, 5435),
        container('side-blog-redis-1', 'side-blog', 6389),
        container(f'{P}-search-1', P, 9200),
    ],
    listeners=[('com.docker.backend', 6379), ('com.docker.backend', 5432), ('postgres', 5434)],
)


class EveryClashInOneDiagnosisTest(unittest.TestCase):
    def test_all_the_taken_ports_and_a_free_one_for_each(self):
        machine = Machine(wanted=(6379, 5432, 5434, 9200, 8888), **CROWDED)
        d = diagnose(UP, 1, bind(6379), machine, project=P)
        self.assertEqual(
            d['message'],
            'Port 6379 is taken by container other-shop-redis-1, which is not this '
            'project’s. Also taken: 5432 (container side-blog-db-1), 5434 (postgres). '
            'Free right now: 6379→6390, 5432→5442, 5434→5444.',
        )
        self.assertIn('exactly those, all in one edit', d['action'])
        self.assertIn('never stop what holds them', d['action'])
        self.assertEqual(d['key'], 'port_in_use:6379')
        self.assertNotIn('move', d)

    def test_a_suggested_port_is_free_and_no_two_suggestions_are_the_same(self):
        # 5432 and 5434 are both taken; so are 5442..5444, where the first would land.
        taken = [('zz', p) for p in (5432, 5434, 5442, 5443, 5444)]
        machine = Machine(wanted=(5432, 5434), listeners=taken)
        d = diagnose(UP, 1, bind(5432), machine, project=P)
        self.assertIn('Free right now: 5432→5445, 5434→5446.', d['message'])

    def test_a_port_this_project_will_publish_is_never_suggested(self):
        machine = Machine(wanted=(3000, 3010), listeners=[('node', 3000)])
        d = diagnose(UP, 1, bind(3000), machine, project=P)
        self.assertIn('Free right now: 3000→3011.', d['message'])
        self.assertNotIn('Also taken', d['message'])

    def test_this_projects_own_running_container_is_not_a_clash(self):
        machine = Machine(wanted=(6379, 9200), **CROWDED)
        d = diagnose(UP, 1, bind(6379), machine, project=P)
        self.assertNotIn('9200', d['message'])

    def test_the_list_is_capped(self):
        ports = list(range(4000, 4400, 10))
        machine = Machine(wanted=ports, listeners=[('zz', p) for p in ports])
        d = diagnose(UP, 1, bind(4000), machine, project=P)
        self.assertEqual(d['message'].count('→'), _MAX_PORTS)

    def test_the_compose_file_the_failed_command_named_is_the_one_read(self):
        machine = Machine(wanted=(6379,), **CROWDED)
        up = ['docker', 'compose', '-f', 'docker-compose.dev.yml', '--profile', 'dev', 'up', '-d']
        diagnose(up, 1, bind(6379), machine, project=P)
        self.assertIn(
            ['docker', 'compose', '-f', 'docker-compose.dev.yml', '--profile', 'dev']
            + ['config', '--format', 'json'],
            machine.asked,
        )


class WhenTheComposeFileCannotBeReadTest(unittest.TestCase):
    def _only_the_failing_port(self, argv, **kw):
        machine = Machine(**{**CROWDED, 'wanted': (6379, 5432), **kw})
        d = diagnose(argv, 1, bind(6379), machine, project=P)
        self.assertTrue(d['message'].endswith('Free right now: 6379→6390.'), d['message'])
        self.assertNotIn('Also taken', d['message'])
        return machine

    def test_a_file_outside_the_project_another_project_or_a_prefix_is_never_read(self):
        for argv in (
            ['docker', 'compose', '-f', '../zz-other/docker-compose.yml', 'up', '-d'],
            ['docker', 'compose', '-f', '/zz/abs/docker-compose.yml', 'up', '-d'],
            ['docker', 'compose', '-p', 'zz-other', 'up', '-d'],
            ['docker', 'compose', '--project-directory', '../zz', 'up', '-d'],
            ['env', 'ZZ_PORT=1', 'docker', 'compose', 'up', '-d'],
            ['./docker', 'compose', 'up', '-d'],
            ['docker-compose', 'up', '-d'],
            ['npm', 'run', 'dev'],
        ):
            with self.subTest(argv=argv):
                machine = self._only_the_failing_port(argv)
                self.assertFalse([a for a in machine.asked if a[:2] == ['docker', 'compose']])

    def test_a_config_that_does_not_parse_gives_the_failing_port_alone(self):
        for out in ('', 'zz: no configuration file provided\n', '{"services": [1]}', '{"zz": 1}'):
            with self.subTest(out=out):
                self._only_the_failing_port(UP, config_out=out)

    def test_with_the_machine_unreadable_nothing_is_called_free(self):
        d = diagnose(UP, 1, bind(6379), lambda argv: '', project=P)
        self.assertEqual(d['message'], 'Port 6379 is taken by something varic could not name.')

    def test_a_port_held_by_this_projects_own_container_gets_no_such_list(self):
        machine = Machine(wanted=(9200, 6379), **CROWDED)
        d = diagnose(UP, 1, bind(9200), machine, project=P)
        self.assertIn('this project’s own container', d['message'])
        self.assertNotIn('Free right now', d['message'])


if __name__ == '__main__':
    unittest.main()
