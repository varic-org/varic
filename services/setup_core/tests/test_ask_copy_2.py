"""A card that stops, pauses, removes or disconnects containers says WHOSE they are, and is never
wrong in the dangerous direction (2026-10-04: a card of bare ids asked to stop another project's
running stack; then a first fix called another project's container "this project's own").

Pure functions: nothing here runs a command.

Run: PYTHONPATH=services python -m unittest setup_core.tests.test_ask_copy_2 -v
"""

import json
import os
import shutil
import tempfile
import unittest
from unittest import mock

from setup_core import classify_rules
from setup_core.ask_copy import containers, ended, listing_argv, recommends, whose_question
from setup_core.ask_copy import permission_question as q
from setup_core.classify_rules import machines_own

P = 'varic-shop-7'


def _id(prefix: str) -> str:
    return (prefix + '0' * 64)[:64]


def row(prefix, name, label='', **more) -> str:
    """One container as `docker ps --no-trunc --format '{{json .}}'` prints it."""
    labels = ','.join(
        [*([f'com.docker.compose.project={label}'] if label else []), *more.get('labels', [])]
    )
    return json.dumps({'ID': _id(prefix), 'Names': name, 'Labels': labels, 'State': 'running'})


def rows(*containers) -> str:
    """`LISTING`'s output for `(id prefix, name, compose project)`, under a CLI warning."""
    warning = 'WARNING: Error loading config file: open /Users/zz/.docker/config.json: denied\n'
    return warning + ''.join(row(*c) + '\n' for c in containers)


OTHERS = rows(
    ('05a05db0d39d', 'other-shop-backend-1', 'other-shop'),
    ('803bda24d678', 'other-shop-db-1', 'other-shop'),
    ('aa11bb22cc33', 'varic-shop-7-mongo-1', P),
)


class WhoseContainersTest(unittest.TestCase):
    def _q(self, argv, listing=OTHERS):
        return whose_question(argv, listing, P)

    def test_ids_are_shown_as_names_and_another_projects_are_called_that(self):
        self.assertEqual(
            self._q(['docker', 'stop', '05a05db0d39d', '803bda24d678']),
            'Stop `other-shop-backend-1`, `other-shop-db-1` on this Mac? `other-shop-backend-1`, '
            '`other-shop-db-1` are not this project’s: they belong to something else running on '
            'this Mac.',
        )

    def test_one_stranger_among_this_projects_own_is_singled_out(self):
        asked = self._q(['docker', 'rm', '-f', 'varic-shop-7-mongo-1', 'other-shop-db-1'])
        self.assertIn('Remove `varic-shop-7-mongo-1`, `other-shop-db-1`', asked)
        self.assertIn('`other-shop-db-1` is not this project’s', asked)
        self.assertTrue(asked.endswith('It deletes data.'))

    def test_this_projects_own_leftover_is_called_its_own(self):
        self.assertEqual(
            self._q(['docker', 'stop', '-t', '5', 'aa11bb22cc33']),
            'Stop this project’s own `varic-shop-7-mongo-1` on this Mac?',
        )

    def test_a_name_wins_over_an_id_that_starts_the_same_as_docker_resolves_it(self):
        for target in ('db', 'cafe'):
            listing = rows(
                (target + '41c0ffee12', 'varic-shop-7-web-1', P), ('9f00aa11bb22', target, '')
            )
            asked = self._q(['docker', 'stop', target], listing)
            self.assertIn(f'`{target}` is not this project’s', asked)
            self.assertNotIn('own', asked)

    def test_an_id_prefix_that_fits_two_containers_or_none_is_not_identified(self):
        listing = rows(('a00000000001', 'varic-shop-7-web-1', P), ('a00000000002', 'zz-db-1', 'zz'))
        for target in ('a', '', 'ffff', '$(docker ps -q)'):
            asked = self._q(['docker', 'stop', target], listing)
            self.assertIn('Varic could not identify it', asked, target)
            self.assertNotIn('own', asked)

    def test_a_name_that_only_starts_like_this_project_is_not_its_own(self):
        listing = rows(('a00000000001', 'varic-shop-7-api-9-db-1', 'varic-shop-7-api-9'))
        asked = self._q(['docker', 'stop', 'varic-shop-7-api-9-db-1'], listing)
        self.assertIn('is not this project’s', asked)
        # No label at all (a `docker run`), or no project known: never "own".
        unlabelled = rows(('a00000000001', 'varic-shop-7-db-1', ''))
        self.assertIn('is not this project’s', self._q(['docker', 'stop', 'a0'], unlabelled))
        named = rows(('a00000000001', 'varic-shop-7-db-1', P))
        self.assertIn('not this project’s', whose_question(['docker', 'stop', 'a0'], named, ''))

    def test_a_custom_container_name_is_this_projects_when_its_label_says_so(self):
        listing = rows(('a00000000001', 'shopdb', P))
        self.assertEqual(
            self._q(['docker', 'stop', 'shopdb'], listing),
            'Stop this project’s own `shopdb` on this Mac?',
        )

    def test_a_line_the_cli_printed_by_itself_is_never_a_container(self):
        noise = 'deadbeefcafe0000\tlooks-like-a-row\t\nWARNING\nerror\n'
        for listing in ('', noise):
            asked = self._q(['docker', 'kill', 'deadbeefcafe'], listing)
            self.assertIn('Stop `deadbeefcafe` on this Mac? Varic could not identify it', asked)

    def test_a_label_cannot_write_a_row_of_its_own(self):
        # Another project's container, labelled so that a tab-separated listing read a second
        # row naming it as this project's.
        forged = f'x\n{_id("bb")}\tother-shop-db-1\t{P}'
        listing = row('aa', 'other-shop-db-1', 'other-shop', labels=[f'zz={forged}'])
        self.assertNotIn('\n', listing)
        asked = self._q(['docker', 'stop', 'other-shop-db-1'], listing + '\n')
        self.assertIn('`other-shop-db-1` is not this project’s', asked)
        # Two project labels in one row: a label written to look like one. Nobody's.
        two = row('aa', 'zz-db-1', 'zz', labels=[f'zz=1,com.docker.compose.project={P}'])
        self.assertIn('is not this project’s', self._q(['docker', 'stop', 'zz-db-1'], two))

    def test_a_row_that_cannot_be_read_voids_the_whole_listing(self):
        good = row('aa', 'varic-shop-7-db-1', P)
        for bad in (
            '{"ID": ',
            '{"ID": 7, "Names": "x"}',
            '{"Names": "x"}',
            '{"ID": "zz", "Names": "x"}',
        ):
            self.assertEqual(containers(f'{good}\n{bad}\n'), [], bad)
            asked = self._q(['docker', 'stop', 'varic-shop-7-db-1'], f'{good}\n{bad}\n')
            self.assertIn('Varic could not identify it', asked)
        self.assertEqual(len(containers(good)), 1)

    def test_every_way_of_halting_or_removing_a_container_is_read(self):
        for argv, verb, targets in (
            (['docker', 'container', 'stop', 'zz-db-1'], 'Stop', ['zz-db-1']),
            (['docker', 'container', 'rm', '-f', 'zz-db-1'], 'Remove', ['zz-db-1']),
            (['docker', 'container', 'kill', 'zz-db-1'], 'Stop', ['zz-db-1']),
            (['docker', 'container', 'pause', 'zz-db-1'], 'Pause', ['zz-db-1']),
            (['docker', 'container', 'remove', 'zz-db-1'], 'Remove', ['zz-db-1']),
            (['docker', 'pause', 'zz-db-1'], 'Pause', ['zz-db-1']),
            (['docker', 'unpause', 'zz-db-1'], 'Unpause', ['zz-db-1']),
            (
                ['docker', 'network', 'disconnect', '-f', 'zz-net', 'zz-db-1'],
                'Disconnect',
                ['zz-db-1'],
            ),
            (['docker', 'rm', 'zz-db-1', '--time', '5'], 'Remove', ['zz-db-1']),
            (['docker', 'stop', '-t5', 'zz-db-1'], 'Stop', ['zz-db-1']),
        ):
            with self.subTest(argv=argv):
                self.assertEqual(ended(argv), targets)
                self.assertTrue(self._q(argv, '').startswith(f'{verb} `zz-db-1` on this Mac?'))
                self.assertEqual(recommends(argv), 'no')

    def test_it_is_only_for_commands_that_name_containers_to_end(self):
        for argv in (
            ['docker', 'compose', 'down'],
            ['docker', 'ps'],
            ['docker', 'run', 'x'],
            ['docker', 'network', 'rm', 'zz-net'],
            ['docker', 'container', 'ls'],
        ):
            self.assertEqual(self._q(argv), '', argv)


class TheLookupIsVaricsOwnDockerTest(unittest.TestCase):
    """What lists the containers runs before the person answers: it is never the agent's file."""

    def setUp(self):
        self.bin = tempfile.mkdtemp(prefix='zz-trusted-')
        self.addCleanup(shutil.rmtree, self.bin, True)
        for name in ('docker', 'podman'):
            path = os.path.join(self.bin, name)
            with open(path, 'w') as fh:
                fh.write('#!/bin/sh\n')
            os.chmod(path, 0o755)
        patch = mock.patch.object(classify_rules, 'TRUSTED_DIRS', (self.bin,))
        patch.start()
        self.addCleanup(patch.stop)

    def test_a_bare_docker_is_resolved_from_a_trusted_folder(self):
        for name in ('docker', 'podman'):
            argv = listing_argv([name, 'stop', 'zz-db-1'])
            self.assertEqual(argv[0], os.path.realpath(os.path.join(self.bin, name)))
            self.assertEqual(argv[1:], ['ps', '-a', '--no-trunc', '--format', '{{json .}}'])

    def test_the_agents_own_argv0_is_never_what_runs(self):
        for argv0 in ('./docker', 'bin/docker', '/tmp/zz/docker', 'docker.sh', 'nerdctl', ''):
            self.assertEqual(listing_argv([argv0, 'stop', 'zz-db-1']), [], argv0)

    def test_with_no_docker_in_a_trusted_folder_nothing_runs(self):
        with mock.patch.object(
            classify_rules, 'TRUSTED_DIRS', (os.path.join(self.bin, 'zz-none'),)
        ):
            self.assertEqual(listing_argv(['docker', 'stop', 'zz-db-1']), [])


class TheCardSaysWhatItRunsWithTest(unittest.TestCase):
    def test_an_env_prefix_that_aims_docker_elsewhere_is_shown(self):
        argv = ['env', 'DOCKER_HOST=tcp://zz.example:2375', 'docker', 'network', 'create', 'zz']
        asked = q(argv)
        self.assertIn('`DOCKER_HOST=tcp://zz.example:2375`', asked)
        self.assertIn('`docker network create zz`', asked)
        self.assertEqual(recommends(argv), 'no')

    def test_a_file_named_docker_is_called_a_file(self):
        asked = q(['./docker', 'compose', 'up', '-d'])
        self.assertIn('`./docker` is a file with the name of docker', asked)
        self.assertEqual(recommends(['./docker', 'compose', 'up', '-d']), 'no')


class TheMachinesOwnDockerTest(unittest.TestCase):
    """A path is the machine's own docker by where it really is, not by what it is called."""

    def setUp(self):
        self.home = os.path.realpath(tempfile.mkdtemp(prefix='zz-home-'))
        self.addCleanup(shutil.rmtree, self.home, True)
        self.trusted = os.path.join(self.home, 'trusted')
        os.makedirs(self.trusted)
        self.real = os.path.join(self.trusted, 'docker')
        with open(self.real, 'w') as fh:
            fh.write('#!/bin/sh\n')
        os.chmod(self.real, 0o755)
        patch = mock.patch.object(classify_rules, 'TRUSTED_DIRS', (self.trusted,))
        patch.start()
        self.addCleanup(patch.stop)

    def _link(self, name, target):
        path = os.path.join(self.home, name)
        os.symlink(target, path)
        return path

    def test_a_link_into_a_trusted_folder_is_the_machines_own(self):
        link = self._link('zz-local-docker', self.real)
        self.assertTrue(machines_own(link))
        self.assertTrue(machines_own(self.real))
        self.assertTrue(machines_own('docker'))

    def test_a_dangling_link_a_link_elsewhere_and_a_path_through_are_not(self):
        other = os.path.join(self.home, 'zz-other')
        with open(other, 'w') as fh:
            fh.write('#!/bin/sh\n')
        for path in (
            self._link('zz-dangling', os.path.join(self.trusted, 'zz-gone')),
            self._link('zz-elsewhere', other),
            os.path.join(self.trusted, '..', 'zz-other'),
            './docker',
            'bin/docker',
        ):
            self.assertFalse(machines_own(path), path)

    def test_the_lookup_takes_a_link_on_the_path_by_its_real_path(self):
        bin_dir = os.path.join(self.home, 'zz-bin')
        os.makedirs(bin_dir)
        os.symlink(self.real, os.path.join(bin_dir, 'docker'))
        with mock.patch.dict(os.environ, {'PATH': bin_dir}):
            with mock.patch.object(classify_rules, 'TRUSTED_DIRS', (self.trusted + '-not',)):
                self.assertEqual(listing_argv(['docker', 'stop', 'zz']), [])
            hidden = os.path.join(self.home, 'zz-empty')
            with mock.patch.object(classify_rules, 'TRUSTED_DIRS', (hidden, self.trusted)):
                os.rename(self.real, self.real + '.moved')
                os.symlink(self.real + '.moved', self.real)
                self.assertEqual(listing_argv(['docker', 'stop', 'zz'])[0], self.real + '.moved')


class AimedByAFlagTest(unittest.TestCase):
    def test_the_flag_forms_get_the_same_card_as_the_env_forms(self):
        for argv, shown in (
            (['docker', 'compose', '-p', 'other-shop', 'up', '-d'], '`-p other-shop`'),
            (['docker', 'compose', '--project-name=zz-other', 'up'], '`--project-name=zz-other`'),
            (['docker', '--host', 'tcp://zz.example:2375', 'ps'], '`--host tcp://zz.example:2375`'),
            (['docker', '-H', 'tcp://zz.example:2375', 'ps'], '`-H tcp://zz.example:2375`'),
            (['docker', '--context', 'zz', 'ps'], '`--context zz`'),
            (['docker', 'context', 'use', 'zz'], '`context use zz`'),
            (
                [
                    'timeout',
                    '60',
                    'env',
                    'COMPOSE_PROJECT_NAME=zz-other',
                    'docker',
                    'compose',
                    'up',
                ],
                '`COMPOSE_PROJECT_NAME=zz-other`',
            ),
        ):
            with self.subTest(argv=argv):
                asked = q(argv)
                self.assertIn(shown, asked)
                self.assertIn('another project or another Docker', asked)
                self.assertEqual(recommends(argv), 'no')


if __name__ == '__main__':
    unittest.main()
