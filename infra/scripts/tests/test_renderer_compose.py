"""The render sidecar's containment is its compose stanza, so the stanza is tested.

WHY THIS FILE EXISTS. `renderer` runs Chromium on HTML a model wrote. What stops that page
reaching the database, the network or a secret is not code — it is `network_mode: none`,
a read-only rootfs, dropped capabilities, a non-root user and the absence of any
`env_file`. Each is one line of YAML that a tidy-up can delete while every other gate stays
green, and a deleted one looks exactly like one that was never needed. The same goes for the
two lines that connect it: without the mount or the env on `backend`, chat quietly goes back
to handing people an HTML file.

Both compose files are held to it: local dev must match what is deployed.

Read as text, like test_celery_queues.py — no YAML dependency to install, and it reads the
files a deploy actually uses.

Run: python3 -m unittest discover -s infra/scripts/tests -p 'test_*.py'
"""

import os
import re
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
COMPOSES = ('docker-compose.prod.yml', 'docker-compose.yml')
MOUNT = 'renderer_sock:/run/renderer:ro'
ENV = 'VARIC_RENDERER_SOCKET=/run/renderer/render.sock'

#: Keys the sidecar must not have. `networks` and `depends_on` are here with the rest: either
#: one is a way for it to reach, or to gate, a service that holds secrets.
FORBIDDEN = ('ports', 'env_file', 'environment', 'networks', 'depends_on', 'privileged', 'cap_add')


def _read(*parts) -> str:
    with open(os.path.join(ROOT, *parts), encoding='utf-8') as fh:
        return fh.read()


def _section(text: str, name: str, indent: str) -> str:
    """The lines under `<indent><name>:`, up to the next key at that depth or shallower."""
    found = re.search(
        rf'^{indent}{re.escape(name)}:[^\n]*\n((?:(?:{indent} [^\n]*)?\n)*)', text, re.M
    )
    return found.group(1) if found else ''


def _compose(compose: str) -> str:
    """The file as YAML sees it: without its comment lines. A commented-out line still
    contains the words a test looks for, and a comment at a key's depth would end `_section`
    early where YAML reads straight on."""
    return ''.join(
        line
        for line in _read(compose).splitlines(keepends=True)
        if not line.lstrip().startswith('#')
    )


def _service(compose: str, name: str) -> str:
    return _section(_section(_compose(compose), 'services', ''), name, '  ')


def _items(block: str, key: str) -> list:
    return re.findall(r'(?m)^      - (.+)$', _section(block, key, '    '))


def _keys(block: str) -> set:
    return set(re.findall(r'^    ([a-z_]+):', block, re.M))


class TheSidecarIsSealed(unittest.TestCase):
    def test_the_parse_still_finds_services(self):
        """If the walk stops finding blocks, every absence asserted below passes vacuously."""
        for compose in COMPOSES:
            self.assertIn('build', _keys(_service(compose, 'backend')), compose)
            self.assertIn('ports', _keys(_service(compose, 'nginx') or _service(compose, 'front')))
            self.assertIn('build', _keys(_service(compose, 'renderer')), compose)

    def test_it_has_no_network_at_all(self):
        for compose in COMPOSES:
            self.assertRegex(
                _service(compose, 'renderer'), r'(?m)^    network_mode: none$', compose
            )

    def test_its_root_filesystem_is_read_only(self):
        for compose in COMPOSES:
            self.assertRegex(_service(compose, 'renderer'), r'(?m)^    read_only: true$', compose)

    def test_it_drops_every_capability_and_cannot_gain_one(self):
        for compose in COMPOSES:
            block = _service(compose, 'renderer')
            self.assertRegex(_section(block, 'cap_drop', '    '), r'^\s+- ALL\n$', compose)
            self.assertIn(
                'no-new-privileges:true', _section(block, 'security_opt', '    '), compose
            )

    def test_it_does_not_run_as_root(self):
        for compose in COMPOSES:
            found = re.search(r'(?m)^    user: "(\d+):(\d+)"$', _service(compose, 'renderer'))
            self.assertTrue(found, f'{compose}: no numeric user')
            self.assertNotIn('0', found.groups(), compose)

    def test_it_is_handed_no_secret_no_port_and_nothing_to_wait_for(self):
        for compose in COMPOSES:
            leaked = _keys(_service(compose, 'renderer')) & set(FORBIDDEN)
            self.assertEqual(leaked, set(), f'{compose}: renderer must not carry {sorted(leaked)}')

    def test_it_is_bounded_in_memory_pids_and_cpu(self):
        for compose in COMPOSES:
            keys = _keys(_service(compose, 'renderer'))
            for bound in ('mem_limit', 'memswap_limit', 'pids_limit', 'cpus'):
                self.assertIn(bound, keys, f'{compose}: {bound}')

    def test_the_only_thing_shared_with_it_is_a_tmpfs_volume_for_the_socket(self):
        for compose in COMPOSES:
            volume = _section(_section(_compose(compose), 'volumes', ''), 'renderer_sock', '  ')
            self.assertIn('type: tmpfs', volume, compose)
            mounts = _section(_service(compose, 'renderer'), 'volumes', '    ')
            self.assertIn('- renderer_sock:/run/renderer\n', mounts, compose)

    def test_prod_mounts_nothing_else_into_it(self):
        mounts = _section(_service('docker-compose.prod.yml', 'renderer'), 'volumes', '    ')
        self.assertEqual(re.findall(r'(?m)^\s+- (\S+)', mounts), ['renderer_sock:/run/renderer'])

    def test_dev_adds_only_its_own_source_read_only(self):
        mounts = _section(_service('docker-compose.yml', 'renderer'), 'volumes', '    ')
        self.assertEqual(
            sorted(re.findall(r'(?m)^\s+- (\S+)', mounts)),
            [
                './services/llm_core:/app/llm_core:ro',
                './services/renderer:/app/renderer:ro',
                'renderer_sock:/run/renderer',
            ],
        )


#: The stanza, whole. An ALLOWLIST on purpose: a list of forbidden keys cannot name the next
#: way out (`pid: host`, `devices`, `volumes_from`, `extends`, a merge key, `secrets`), and a
#: key that is merely present says nothing about its value (`mem_limit: 0`).
SCALARS = {
    'network_mode': 'none',
    'user': '"10001:10001"',
    'read_only': 'true',
    'init': 'true',
    'shm_size': '256m',
    'mem_limit': '1536m',
    'memswap_limit': '1536m',
    'pids_limit': '512',
    'cpus': '1.5',
}
LISTS = {
    'cap_drop': ['ALL'],
    'security_opt': ['no-new-privileges:true'],
    'tmpfs': ['/tmp:rw,nosuid,nodev,size=256m,mode=1777'],
}
BLOCKS = ('build', 'volumes', 'healthcheck')
RESTART = {'docker-compose.prod.yml': 'always', 'docker-compose.yml': 'unless-stopped'}
#: The name a release publishes the prod image under (dev only builds).
IMAGE = {
    'docker-compose.prod.yml': {'image': 'ghcr.io/varic-org/varic-renderer:${VARIC_VERSION:-local}'}
}
VOLUME = (
    '    driver: local\n'
    '    driver_opts:\n'
    '      type: tmpfs\n'
    '      device: tmpfs\n'
    '      o: "size=64k,uid=10001,gid=10001,mode=0755"\n'
)


class TheStanzaIsExactlyThis(unittest.TestCase):
    def test_it_has_these_keys_and_no_others(self):
        for compose in COMPOSES:
            block = _service(compose, 'renderer')
            top = [line for line in block.splitlines() if re.match(r'^    \S', line)]
            keys = [re.match(r'^    ([a-z_]+):', line) for line in top]
            # Every line at key depth is a plain key: no quoted key, no `<<:` merge.
            self.assertTrue(
                all(keys), f'{compose}: {[t for t, k in zip(top, keys, strict=True) if not k]}'
            )
            self.assertEqual(
                sorted(k.group(1) for k in keys),
                sorted([*SCALARS, *LISTS, *BLOCKS, 'restart', *IMAGE.get(compose, {})]),
                compose,
            )

    def test_every_value_is_the_one_that_was_reviewed(self):
        for compose in COMPOSES:
            block = _service(compose, 'renderer')
            for key, want in {
                **SCALARS,
                'restart': RESTART[compose],
                **IMAGE.get(compose, {}),
            }.items():
                got = re.findall(rf'(?m)^    {key}: (.+)$', block)
                self.assertEqual(got, [want], f'{compose}: {key}')
            for key, want in LISTS.items():
                self.assertEqual(_items(block, key), want, f'{compose}: {key}')

    def test_its_health_is_asked_of_the_renderer_itself(self):
        for compose in COMPOSES:
            health = _section(_service(compose, 'renderer'), 'healthcheck', '    ')
            self.assertIn(
                '      test: ["CMD", "python", "-m", "renderer.health"]\n', health, compose
            )

    def test_the_socket_volume_is_exactly_a_small_tmpfs_owned_by_the_sidecar(self):
        for compose in COMPOSES:
            volume = _section(_section(_compose(compose), 'volumes', ''), 'renderer_sock', '  ')
            self.assertEqual(volume.rstrip('\n') + '\n', VOLUME, compose)

    def test_only_the_api_and_the_worker_hold_the_socket_and_only_read_only(self):
        for compose in COMPOSES:
            services = _section(_compose(compose), 'services', '')
            for name in re.findall(r'(?m)^  ([a-z-]+):', services):
                uses = re.findall(r'renderer_sock\S*', _section(services, name, '  '))
                want = {
                    'renderer': ['renderer_sock:/run/renderer'],
                    'backend': [MOUNT],
                    'celery': [MOUNT],
                }.get(name, [])
                self.assertEqual(uses, want, f'{compose}: {name}')


class TheApiCanReachIt(unittest.TestCase):
    def test_backend_and_celery_mount_the_socket_read_only_and_are_told_where_it_is(self):
        for compose in COMPOSES:
            for service in ('backend', 'celery'):
                block = _service(compose, service)
                self.assertIn(f'- {MOUNT}\n', block, f'{compose}: {service} has no socket mount')
                self.assertIn(f'- {ENV}\n', block, f'{compose}: {service} is not told the socket')

    def test_services_that_never_render_do_not_get_it(self):
        for compose in COMPOSES:
            for service in ('boxlink', 'celery-beat', 'db', 'redis'):
                self.assertNotIn('renderer', _service(compose, service), f'{compose}: {service}')

    def test_nothing_waits_for_it(self):
        """An optional capability must not gate the API or `run backend migrate`."""
        for compose in COMPOSES:
            services = _section(_compose(compose), 'services', '')
            for name in re.findall(r'(?m)^  ([a-z-]+):', services):
                waits = _section(_section(services, name, '  '), 'depends_on', '    ')
                self.assertNotIn('renderer', waits, f'{compose}: {name} depends_on renderer')


class TheApiImageNeverGrowsABrowser(unittest.TestCase):
    def test_no_playwright_in_the_api_image_or_its_requirements(self):
        for parts in (
            ('services', 'backend', 'Dockerfile.prod'),
            ('services', 'backend', 'Dockerfile'),
            ('services', 'backend', 'requirements.txt'),
        ):
            self.assertNotIn('playwright', _read(*parts).lower(), '/'.join(parts))

    def test_the_sidecar_image_can_find_the_chromium_it_has_to_kill(self):
        """The wall finds Chromium with `ps`, which python:3.12-slim does not have. Without it
        nothing raises: a render killed at the wall just leaves its browser running."""
        self.assertRegex(
            _read('services', 'renderer', 'Dockerfile'), r'apt-get install[^\n]*\bprocps\b'
        )

    def test_the_sidecar_image_pins_playwright_exactly(self):
        pins = re.findall(
            r'(?m)^playwright(\S*)$', _read('services', 'renderer', 'requirements.txt')
        )
        self.assertEqual(len(pins), 1, pins)
        self.assertRegex(pins[0], r'^==\d+\.\d+\.\d+$')


if __name__ == '__main__':
    unittest.main()
