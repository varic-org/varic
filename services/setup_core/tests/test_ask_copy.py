"""A permission card asks what the command would DO, in one sentence -- not "Install" for all.

Run: PYTHONPATH=services python -m unittest setup_core.tests.test_ask_copy -v
"""

import unittest

from setup_core.ask_copy import permission_question as q
from setup_core.ask_copy import recommends


class PermissionQuestionTest(unittest.TestCase):
    def test_each_kind_of_ask_gets_its_own_question(self):
        for argv, want in (
            (
                ['git', 'commit', '-m', 'wip'],
                'Let setup run `git commit -m wip` in your repository?',
            ),
            (
                ['docker', 'compose', 'up', '-d'],
                'Start containers with docker compose on this Mac?',
            ),
            (['nvm', 'install', '22'], 'Install Node 22 on this Mac?'),
            (['brew', 'install', 'postgresql@16'], 'Install postgresql@16 on this Mac?'),
            (['npm', 'install', '-g', 'pnpm'], 'Install pnpm for every project on this Mac?'),
            (['node', '-e', 'console.log(1)'], 'Let setup run a node program it wrote inline?'),
            (['rm', '-rf', 'data'], 'Let setup run `rm -rf data`? It deletes data.'),
            (
                ['psql', '-h', 'db.prod', 'app'],
                'Let setup connect to a database with `psql -h db.prod app`?',
            ),
            (['cat', '/etc/hosts'], 'Let setup run `cat /etc/hosts`?'),
        ):
            with self.subTest(argv=argv):
                self.assertEqual(q(argv), want)

    def test_the_cage_names_its_own_machine_and_the_address(self):
        self.assertEqual(
            q(['curl', 'http://169.254.10.1/latest/'], where='the box'),
            'Let setup reach 169.254.10.1 (link-local address) from the box?',
        )

    def test_a_wrapped_command_is_asked_about_as_itself(self):
        self.assertEqual(q(['env', 'X=1', 'brew', 'install', 'jq']), 'Install jq on this Mac?')


class RecommendedAnswerTest(unittest.TestCase):
    """The one-click answer on a permission card. Reaching the network a machine sits on is
    never the recommended yes: the card says why it can be the credentials service."""

    def test_an_internal_address_recommends_no(self):
        for argv in (
            ['curl', '-s', 'http://169.254.169.254/'],
            ['curl', 'http://2852039166/'],
            ['curl', 'http://10.0.0.5:8080/'],
            ['env', 'curl', 'http://192.168.1.1/'],
        ):
            with self.subTest(argv=argv):
                self.assertEqual(recommends(argv), 'no')

    def test_an_ordinary_machine_change_recommends_yes(self):
        for argv in (['brew', 'install', 'jq'], ['docker', 'compose', 'up', '-d']):
            with self.subTest(argv=argv):
                self.assertEqual(recommends(argv), 'yes')

    def test_a_long_command_is_cut_and_never_empty(self):
        self.assertTrue(q(['git', 'push', 'origin', 'x' * 80]).endswith('…` in your repository?'))
        self.assertEqual(q([]), 'Let setup run this command?')


class DependencyChangeQuestionTest(unittest.TestCase):
    def test_a_dependency_change_says_what_it_edits_and_recommends_against(self):
        argv = ['npm', 'install', '@clerk/nextjs@latest']
        self.assertEqual(
            q(argv),
            "Change the project's dependencies (npm install @clerk/nextjs@latest)? "
            'This edits package.json.',
        )
        self.assertEqual(recommends(argv), 'no')
        self.assertEqual(
            q(['poetry', 'add', 'requests'], where='the box'),
            "Change the project's dependencies (poetry add requests)? This edits pyproject.toml.",
        )

    def test_a_lockfile_install_is_not_a_dependency_change(self):
        self.assertEqual(recommends(['pnpm', 'install', '--frozen-lockfile']), 'yes')
