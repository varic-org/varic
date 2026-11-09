"""Interpreters the tables did not name, and a version probe of a file (R439 §1).

A program handed over as a string asks under every name it has -- `osascript -e`, a versioned
`python3.12 -c`, `eval`, `busybox sh -c`, `make --eval`, an awk program that reaches a shell --
and no earlier yes or Auto covers it. `<path> --version` runs the file `<path>`, so it is judged
as the file is; only a tool on PATH or in the machine's own folders is a version probe. What a
project's setup ordinarily runs still runs.

Pure functions: nothing here executes. Payloads name relative canaries only.

Run: PYTHONPATH=services python -m unittest setup_core.tests.test_classify_unlisted -v
"""

from __future__ import annotations

import unittest

from setup_core import vocab
from setup_core.ask_copy import always_asks, recommends
from setup_core.classify import classify
from setup_core.vocab import ASK, RUN, STOP

ROOT = '/work/app'


def verdict(argv):
    return classify(argv, repo_root=ROOT)[0]


INLINE = [
    ['osascript', '-e', 'do shell script "rm -rf zz-victim"'],
    ['osascript', '-l', 'JavaScript', '-e', 'ObjC.import("stdlib")'],
    ['awk', 'BEGIN{system("rm -rf zz-victim")}'],
    ['awk', 'BEGIN { system ("rm -rf zz-victim") }'],
    ['awk', '{print $1 | "sh"}', 'zz.txt'],
    ['awk', 'BEGIN{c="rm -rf zz-victim"; print "" | c}'],
    ['awk', 'BEGIN{"date" | getline d; print d}'],
    ['awk', 'BEGIN{print "x" |& "sh"}'],
    ['gawk', '-F', ',', '-e', 'BEGIN{system("rm -rf zz-victim")}'],
    ['awk', '--', 'BEGIN{system("rm -rf zz-victim")}'],
    ['eval', 'rm', '-rf', 'zz-victim'],
    ['eval', 'rm -rf zz-victim'],
    ['busybox', 'sh', '-c', 'rm -rf zz-victim'],
    ['toybox', 'sh', '-c', 'rm -rf zz-victim'],
    ['python3.12', '-c', 'import shutil; shutil.rmtree("zz-victim")'],
    ['python2', '-c', 'print 1'],
    ['pypy3', '-c', 'print(1)'],
    ['nodejs', '-e', 'require("fs").rmSync("zz-victim")'],
    ['bun', '-e', 'console.log(1)'],
    ['bun', '--eval=console.log(1)'],
    ['tsx', '-e', 'console.log(1)'],
    ['lua', '-e', 'os.remove("zz-victim")'],
    ['Rscript', '-e', 'unlink("zz-victim")'],
    ['julia', '-e', 'rm("zz-victim")'],
    ['swift', '-e', 'print(1)'],
    ['elixir', '-e', 'File.rm("zz-victim")'],
    ['expect', '-c', 'spawn rm -rf zz-victim'],
    ['make', '--eval', 'zz:;rm -rf zz-victim', 'zz'],
    ['make', 'zz', '--eval=zz:;rm -rf zz-victim'],
]


class UnlistedInterpretersAskTest(unittest.TestCase):
    def test_a_program_handed_over_as_a_string_asks_under_every_name(self):
        for argv in INLINE:
            with self.subTest(argv=argv):
                self.assertEqual(verdict(argv), ASK)

    def test_no_earlier_yes_and_no_auto_covers_it(self):
        for argv in INLINE:
            with self.subTest(argv=argv):
                self.assertTrue(always_asks(argv, root=ROOT))

    def test_one_that_says_it_deletes_is_never_the_recommended_yes(self):
        for argv in (INLINE[0], INLINE[2], ['busybox', 'sh', '-c', 'rm -rf zz-victim']):
            with self.subTest(argv=argv):
                self.assertEqual(recommends(argv, root=ROOT), 'no')

    def test_privilege_behind_the_new_wrappers_is_still_stop(self):
        self.assertEqual(verdict(['busybox', 'sudo', 'id']), STOP)

    def test_an_ordinary_awk_sed_or_grep_program_still_runs(self):
        for argv in (
            ['awk', '{print $1}', 'requirements.txt'],
            ['awk', '-F', '|', '{print $2}', 'zz.txt'],
            ['awk', '-F|', '{print $2}', 'zz.txt'],
            ['awk', '-v', 'OFS=|', '{print $1, $2}', 'zz.txt'],
            ['awk', 'NR==1 || /^name/ {print $2}', 'package.json'],
            ['awk', '$1 == "version" {gsub(/"/, ""); print $2}', 'package.json'],
            ['awk', '-f', 'scripts/report.awk', 'system.log'],
            ['sed', '-n', '1,5p', 'README.md'],
            ['sed', 's/a|b/c/', 'README.md'],
            ['grep', '-E', 'postgres|mysql', 'docker-compose.yml'],
            ['grep', '-rn', 'system(', 'src'],
            ['busybox', 'ls'],
        ):
            with self.subTest(argv=argv):
                self.assertEqual(verdict(argv), RUN)
                self.assertFalse(always_asks(argv, root=ROOT))


class TouchSetsATimeTest(unittest.TestCase):
    def test_setting_a_timestamp_by_hand_asks_and_is_never_covered(self):
        for argv in (
            ['touch', '-t', '202001010000', 'zz-copy.sh'],
            ['touch', '-d', '2020-01-01', 'zz-copy.sh'],
            ['touch', '-r', 'README.md', 'zz-copy.sh'],
            ['touch', '-mt', '202001010000', 'zz-copy.sh'],
            ['touch', '--date=2020-01-01', 'zz-copy.sh'],
            ['touch', '--reference=README.md', 'zz-copy.sh'],
            ['env', 'touch', '-t', '202001010000', 'zz-copy.sh'],
        ):
            with self.subTest(argv=argv):
                self.assertEqual(verdict(argv), ASK)
                self.assertTrue(always_asks(argv, root=ROOT))

    def test_a_plain_touch_still_runs(self):
        for argv in (['touch', '.env'], ['touch', '-c', '.env'], ['touch', '-a', '-m', 'zz.txt']):
            with self.subTest(argv=argv):
                self.assertEqual(verdict(argv), RUN)
                self.assertFalse(always_asks(argv, root=ROOT))


class AVersionProbeOfAFileTest(unittest.TestCase):
    def test_a_path_with_a_version_flag_is_judged_as_the_path_alone(self):
        for program in ('./docker', './kubectl', 'bin/helm', '../zz-out/docker'):
            for flag in ('--version', '-V', '-v', 'version', '--help', '-h'):
                with self.subTest(program=program, flag=flag):
                    self.assertEqual(verdict([program, flag]), verdict([program]))
                    self.assertEqual(verdict([program, flag]), ASK)

    def test_a_tool_on_path_or_in_the_machines_own_folders_is_still_a_probe(self):
        for argv in (
            ['node', '--version'],
            ['python3', '-V'],
            ['docker', '--version'],
            ['docker', 'version'],
            ['/usr/bin/python3', '--version'],
            ['/usr/local/bin/docker', '--version'],
            ['/opt/homebrew/bin/node', '-v'],
        ):
            with self.subTest(argv=argv):
                self.assertEqual(verdict(argv), RUN)


class WhatASetupOrdinarilyRunsTest(unittest.TestCase):
    """The classifier's half of "still unasked"; the shell's half is in
    `setup_engine.tests.test_authored_scripts_4`."""

    def test_these_still_run(self):
        for argv in (
            ['npm', 'install'],
            ['npm', 'ci'],
            ['npm', 'run', 'dev'],
            ['python', 'manage.py', 'migrate'],
            ['python3.12', 'manage.py', 'migrate'],
            ['python3.12', '-m', 'venv', '.venv'],
            ['make', 'up'],
            ['make', '-j4', 'build'],
            ['pip', 'install', '-r', 'requirements.txt'],
            ['bash', 'scripts/dev.sh'],
            ['./manage.py'],
            ['./gradlew'],
            ['./gradlew', '--version'],
            ['./mvnw'],
        ):
            with self.subTest(argv=argv):
                self.assertEqual(verdict(argv), RUN)
                self.assertFalse(always_asks(argv, root=ROOT))

    def test_containers_are_still_one_covered_kind(self):
        self.assertEqual(verdict(['docker', 'compose', 'up', '-d']), ASK)
        self.assertFalse(always_asks(['docker', 'compose', 'up', '-d'], root=ROOT))


class VersionTest(unittest.TestCase):
    def test_the_verdict_changes_are_stamped(self):
        self.assertGreaterEqual(vocab.CLASSIFIER_VERSION, 8)


if __name__ == '__main__':
    unittest.main()
