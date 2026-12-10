"""Version ranges a repository writes: PEP 440, npm semver, Poetry and RubyGems.

Run: PYTHONPATH=services python -m unittest setup_core.tests.test_runtimes_semver -v
"""

from __future__ import annotations

import unittest

from setup_core.runtimes_semver import key, newest_first, satisfies, stable, valid_range


class Pep440Test(unittest.TestCase):
    def test_ranges(self):
        for spec, version, want in (
            ('>=3.8,<4', '3.12.1', True),
            ('>=3.8,<4', '4.0.0', False),
            ('>=3.8, <3.12', '3.11.9', True),
            ('>=3.8, <3.12', '3.12.0', False),
            ('~=3.9', '3.13.0', True),
            ('~=3.9.5', '3.9.21', True),
            ('~=3.9.5', '3.10.0', False),
            ('==3.9.*', '3.9.5', True),
            ('==3.9.*', '3.10.0', False),
            ('==3.9', '3.9.0', True),
            ('==3.9', '3.9.5', False),
            ('!=3.9.*,>=3.8', '3.9.1', False),
            ('!=3.9.*,>=3.8', '3.10.1', True),
            ('>3.8', '3.8.1', True),
            ('<=3.11', '3.11.0', True),
        ):
            with self.subTest(spec=spec, version=version):
                self.assertIs(satisfies(spec, version), want)


class PoetryAndGemTest(unittest.TestCase):
    def test_caret_tilde_and_pessimistic(self):
        for spec, version, want in (
            ('^3.8', '3.12.1', True),
            ('^3.8', '4.0.0', False),
            ('^0.2.3', '0.2.9', True),
            ('^0.2.3', '0.3.0', False),
            ('~3.9', '3.9.9', True),
            ('~3.9', '3.10.0', False),
            ('~> 3.1', '3.3.6', True),
            ('~> 3.1', '4.0.0', False),
            ('~>3.1.4', '3.1.6', True),
            ('~>3.1.4', '3.2.0', False),
            ('>= 2.7, < 3.2', '3.1.4', True),
        ):
            with self.subTest(spec=spec, version=version):
                self.assertIs(satisfies(spec, version), want)


class NpmTest(unittest.TestCase):
    def test_ranges(self):
        for spec, version, want in (
            ('>=18 <21', '20.18.1', True),
            ('>=18 <21', '21.0.0', False),
            ('>=18 <21', '17.9.1', False),
            ('^18.2', '18.20.8', True),
            ('^18.2', '19.0.0', False),
            ('~18.2.0', '18.2.9', True),
            ('~18.2.0', '18.3.0', False),
            ('18', '18.20.8', True),
            ('18.x', '18.1.0', True),
            ('=18', '18.1.0', True),
            ('16 || 18', '18.2.0', True),
            ('16 || 18', '20.2.0', False),
            ('18 - 20', '20.9.0', True),
            ('18 - 20', '21.0.0', False),
            ('>18', '18.5.0', False),
            ('>18', '19.0.0', True),
            ('<=18', '18.20.8', True),
            ('*', '22.0.0', True),
        ):
            with self.subTest(spec=spec, version=version):
                self.assertIs(satisfies(spec, version, npm=True), want)


class GrammarTest(unittest.TestCase):
    def test_not_a_range(self):
        for spec in ('18; touch x', 'ref:main', 'path:/etc', 'latest', '', '>=$(id)', 'lts/*'):
            with self.subTest(spec=spec):
                self.assertFalse(valid_range(spec))
                self.assertFalse(satisfies(spec, '18.0.0', npm=True))

    def test_keys_and_stability(self):
        self.assertEqual(key('temurin-17.0.13+11'), (17, 0, 13, 11))
        self.assertEqual(key('v18.1.0'), (18, 1, 0))
        for v in ('3.13.0rc1', '1.22rc1', '3.13t', '3.4.0-preview1', 'nightly'):
            self.assertFalse(stable(v), v)
        for v in ('3.13.0', 'temurin-21.0.5+11', '1.75.0'):
            self.assertTrue(stable(v), v)
        self.assertEqual(newest_first(['3.9.5', '3.10.1', '3.9.21']), ['3.10.1', '3.9.21', '3.9.5'])


if __name__ == '__main__':
    unittest.main()
