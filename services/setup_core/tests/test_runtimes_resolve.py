"""R743 §2-3: which exact versions satisfy what the repository asked for, and what is said.

Run: PYTHONPATH=services python -m unittest setup_core.tests.test_runtimes_resolve -v
"""

from __future__ import annotations

import unittest

from setup_core.runtimes import (
    CONSENT_PROGRAM,
    DEFAULTS,
    Need,
    Resolved,
    RuntimeStop,
    candidates,
    consent,
    facts_block,
    record,
    runbook_section,
    satisfied_by,
    valid_version,
)

PY = [
    '3.8.18',
    '3.9.5',
    '3.9.20',
    '3.9.21',
    '3.10.14',
    '3.11.9',
    '3.12.7',
    '3.12.8',
    '3.13.0rc1',
    'pypy3.9-7.3',
]
NODE = [
    '16.20.2',
    '18.1.0',
    '18.20.8',
    '19.9.0',
    '20.18.1',
    '21.7.3',
    '22.11.0',
    '24.1.0',
    '25.0.0',
]
JAVA = ['temurin-17.0.9+9', 'temurin-17.0.13+11', 'temurin-21.0.5+11', 'zulu-17.0.13', '17.0.2']


def need(lang, spec, kind, source='f', **kw):
    return Need(lang, spec, kind, source, **kw)


class ExactTest(unittest.TestCase):
    def test_the_version_asked_first_then_the_newest_patch_of_its_minor(self):
        got = candidates(need('python', '3.9.5', 'exact'), PY)
        self.assertEqual(got, ['3.9.5', '3.9.21', '3.9.20'])

    def test_an_exact_version_nobody_lists_is_still_first_to_compile(self):
        self.assertEqual(candidates(need('python', '2.7.18', 'exact'), PY), ['2.7.18'])

    def test_java_exact_takes_its_vendor_build(self):
        got = candidates(need('java', '17.0.9', 'exact', vendor='temurin'), JAVA)
        self.assertEqual(got, ['temurin-17.0.9+9', 'temurin-17.0.13+11'])

    def test_java_takes_what_mise_really_lists(self):
        # `mise ls-remote core:java` 2026.12.5: Temurin 21 is only ever `+N.0.LTS`, and a
        # `17.0.21.1` respin is newer than its `17.0.21`.
        real = ['temurin-17.0.21+9', 'temurin-17.0.21.1+2', 'temurin-21.0.13+9.0.LTS',
                'temurin-21.0.13.1+2.0.LTS', 'temurin-jre-21.0.13+9.0.LTS', 'zulu-21.46.19']  # fmt: skip
        self.assertEqual(candidates(need('java', '21', 'prefix', vendor='temurin'), real),
                         ['temurin-21.0.13.1+2.0.LTS', 'temurin-21.0.13+9.0.LTS'])  # fmt: skip
        self.assertEqual(candidates(need('java', '17', 'prefix', vendor='temurin'), real)[0],
                         'temurin-17.0.21.1+2')  # fmt: skip
        self.assertTrue(valid_version('java', 'temurin-21.0.13.1+2.0.LTS'))
        self.assertFalse(valid_version('java', 'temurin-21.0.13+9.0.LTS; id'))


class PrefixAndChannelTest(unittest.TestCase):
    def test_prefix_is_the_newest_stable_match(self):
        self.assertEqual(candidates(need('node', '18', 'prefix'), NODE), ['18.20.8', '18.1.0'])
        self.assertEqual(candidates(need('python', '3.12', 'prefix'), PY), ['3.12.8', '3.12.7'])
        self.assertEqual(
            candidates(need('java', '17', 'prefix', vendor='temurin'), JAVA),
            ['temurin-17.0.13+11', 'temurin-17.0.9+9'],
        )

    def test_node_lts_is_the_newest_long_term_line(self):
        self.assertEqual(candidates(need('node', 'lts', 'channel'), NODE)[0], '24.1.0')
        self.assertEqual(
            candidates(need('node', 'lts/hydrogen', 'channel'), NODE), ['18.20.8', '18.1.0']
        )

    def test_rust_channel_goes_through_as_written(self):
        self.assertEqual(
            candidates(need('rust', 'nightly-2024-01-01', 'channel'), []), ['nightly-2024-01-01']
        )


class RangeTest(unittest.TestCase):
    def test_the_default_when_it_satisfies(self):
        self.assertEqual(DEFAULTS['python'], '3.12')
        self.assertEqual(candidates(need('python', '>=3.8', 'range'), PY)[0], '3.12.8')

    def test_else_the_highest_release_inside_it(self):
        got = candidates(need('node', '>=18 <21', 'range'), NODE)
        self.assertEqual(got[0], '20.18.1')
        self.assertNotIn('21.7.3', got)
        self.assertEqual(candidates(need('python', '^3.8,<3.11', 'range'), PY)[0], '3.10.14')

    def test_nothing_inside_it_is_a_named_stop(self):
        with self.assertRaises(RuntimeStop) as caught:
            candidates(need('node', '>=30', 'range', source='package.json'), NODE)
        self.assertIn('Node >=30 (`package.json`)', caught.exception.sentence)


class PresentPriorAndStopsTest(unittest.TestCase):
    def test_present_installs_the_default(self):
        self.assertEqual(candidates(need('python', '', 'present'), PY)[0], '3.12.8')
        self.assertEqual(candidates(need('rust', '', 'present'), []), ['stable'])

    def test_the_recorded_version_comes_first_while_it_satisfies(self):
        self.assertEqual(
            candidates(need('node', '18', 'prefix'), NODE, prior='18.1.0')[0], '18.1.0'
        )
        self.assertEqual(
            candidates(need('node', '20', 'prefix'), NODE, prior='18.1.0')[0], '20.18.1'
        )
        self.assertEqual(candidates(need('python', '', 'present'), PY, prior='3.11.9')[0], '3.11.9')

    def test_an_unsupported_implementation_is_a_named_stop(self):
        for lang, spec in (
            ('python', 'pypy3.9-7.3.11'),
            ('ruby', 'jruby-9.4.5.0'),
            ('python', 'graalpy-23'),
        ):
            with self.subTest(spec=spec), self.assertRaises(RuntimeStop) as caught:
                candidates(need(lang, spec, 'exact', source='.x-version'), PY)
            self.assertIn(f'asks for {spec} (`.x-version`)', caught.exception.sentence)


class SatisfiedByTest(unittest.TestCase):
    def test_at_the_precision_declared(self):
        for n, version, want in (
            (need('node', '18', 'prefix'), '18.20.8', True),
            (need('node', '18', 'prefix'), 'v18.1.0', True),
            (need('node', '18', 'prefix'), '20.1.0', False),
            (need('python', '3.9.5', 'exact'), '3.9.5', True),
            (need('python', '3.9.5', 'exact'), '3.9.21', False),
            (need('python', '>=3.8,<4', 'range'), '3.12.1', True),
            (need('go', '1.21.6', 'exact'), 'go1.21.6', True),
            (need('java', '17', 'prefix', vendor='temurin'), 'temurin-17.0.13+11', True),
            (need('java', '17', 'prefix', vendor='temurin'), 'zulu-17.0.13', False),
            (need('java', '17', 'prefix', vendor='temurin'), '17.0.9', True),
            (need('ruby', '3.1.4', 'exact'), '3.1.4p223', True),
            (need('node', 'lts', 'channel'), '22.11.0', True),
            (need('node', 'lts', 'channel'), '21.7.3', False),
            (need('rust', 'stable', 'channel'), '1.80.0', True),
            (need('python', '', 'present'), '3.13.0', True),
            (need('python', '', 'present'), '3.13.0rc1', False),
            (need('python', 'pypy3.9', 'exact'), '3.9.0', False),
        ):
            with self.subTest(need=n, version=version):
                self.assertIs(satisfied_by(n, version), want)


class ArgvWallTest(unittest.TestCase):
    def test_only_versions_pass(self):
        for lang, v in (('python', '3.9.21'), ('node', 'lts'), ('node', 'lts/iron'), ('rust', 'stable'),
                        ('rust', 'nightly-2024-01-01'), ('java', 'temurin-17.0.13+11'), ('maven', '3.9.6')):  # fmt: skip
            self.assertTrue(valid_version(lang, v), (lang, v))
        for lang, v in (('python', 'ref:main'), ('python', 'path:/etc'), ('python', 'system'),
                        ('node', '18; touch x'), ('node', 'latest'), ('node', 'lts/nope'),
                        ('java', 'graalvm-21'), ('go', '1.2.3.4'), ('perl', '5.36'), ('python', '')):  # fmt: skip
            self.assertFalse(valid_version(lang, v), (lang, v))


class WordsTest(unittest.TestCase):
    NEEDS = [
        need('python', '3.9.5', 'exact', source='runtime.txt'),
        need('node', '18', 'prefix', source='frontend/.nvmrc', note='`legacy/.nvmrc` asks for 16'),
        need('go', '', 'present', source='go.mod'),
    ]
    RESOLVED = [
        Resolved('python', '3.9.21', '3.9.5', 'runtime.txt', 'prebuilt', env=(('VIRTUAL_X', '1'),)),
        Resolved('node', '18.20.8', '18', 'frontend/.nvmrc', 'store'),
        Resolved('go', '1.23.4', '', 'go.mod', 'machine'),
    ]

    def test_no_language_files_no_block(self):
        self.assertEqual(facts_block([], []), '')
        self.assertEqual(runbook_section([]), '')

    def test_the_facts_block(self):
        block = facts_block(self.RESOLVED, self.NEEDS)
        self.assertTrue(
            block.startswith("## Runtimes (installed by Varic from this repository's own files")
        )
        self.assertIn(
            '- Python 3.9.21 -- `runtime.txt` asks for 3.9.5; there is no prebuilt 3.9.5 here, so the newest 3.9.',
            block,
        )
        self.assertIn('`python` and `python3` are this one.', block)
        self.assertIn('- Node 18.20.8 -- `frontend/.nvmrc` says 18.', block)
        self.assertIn('`legacy/.nvmrc` asks for 16', block)
        self.assertIn("- Not declared: Go (using this machine's 1.23.4).", block)
        self.assertIn('Set for every command: VIRTUAL_X.', block)
        self.assertIn('stop and name it in `blocked_by`', block)

    def test_a_need_varic_could_not_install_is_said(self):
        block = facts_block([], [need('ruby', '3.1.4', 'exact', source='.ruby-version')])
        self.assertIn(
            '- Ruby -- `.ruby-version` asks for 3.1.4, and Varic could not install it here.', block
        )

    def test_runbook_record_and_consent(self):
        section = runbook_section(self.RESOLVED[:2])
        self.assertTrue(section.startswith('## Runtimes\n'))
        self.assertIn('- Python 3.9.21 (`runtime.txt` asks for 3.9.5)', section)
        self.assertEqual(record(self.RESOLVED), {
            'python': {'version': '3.9.21', 'source': 'store'},
            'node': {'version': '18.20.8', 'source': 'store'},
            'go': {'version': '1.23.4', 'source': 'machine'},
        })  # fmt: skip
        argv, reason = consent(self.RESOLVED[:2], '~/Library/Application Support/varic-runtimes')
        self.assertEqual(argv, [CONSENT_PROGRAM, 'install', 'python@3.9.21', 'node@18.20.8'])
        self.assertIn('(about 190 MB)', reason)
        self.assertIn('Python 3.9.21 (`runtime.txt` asks 3.9.5)', reason)
        self.assertIn('Setup cannot run this project without them.', reason)
        # The card reads as the install it is, not "Let setup run `varic-runtimes inst…`?".
        from setup_core.ask_copy import permission_question

        self.assertEqual(permission_question(argv),
                         'Install Python 3.9.21 and Node 18.20.8 for this project on this Mac?')  # fmt: skip

    def test_the_runbook_says_what_varic_installed_apart_from_what_was_there(self):
        # F8/L2: "Varic installs these" listed a Go the machine already had.
        section = runbook_section(self.RESOLVED)
        ours, _, theirs = section.partition('Already on this machine:')
        self.assertIn('Varic installed', ours)
        self.assertIn('Python 3.9.21', ours)
        self.assertIn('Node 18.20.8', ours)
        self.assertNotIn('Go', ours)
        self.assertIn('- Go 1.23.4', theirs)
        self.assertNotIn('Varic installs', section)
        image = runbook_section([Resolved('node', '22.1.0', '', 'package.json', 'image')])
        self.assertIn('Already in the sandbox image:', image)
        self.assertNotIn('Varic installed', image)

    def test_a_cgo_off_go_is_disclosed(self):
        go = Resolved('go', '1.21.13', '1.21.13', 'go.mod', 'prebuilt',
                      env=(('GOTOOLCHAIN', 'local'), ('CGO_ENABLED', '0')))  # fmt: skip
        block = facts_block([go], [need('go', '1.21.13', 'exact', source='go.mod')])
        self.assertIn('CGO_ENABLED=0 is set by Varic', block)
        self.assertIn('Varic sets CGO_ENABLED=0', runbook_section([go]))


if __name__ == '__main__':
    unittest.main()
