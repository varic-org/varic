"""The classifier is the safety core, so its tests are written as an adversary would.

Run: PYTHONPATH=services python -m unittest setup_core.tests.test_classify -v
"""

from __future__ import annotations

import unittest

from setup_core import vocab
from setup_core.classify import classify, is_destructive
from setup_core.vocab import ASK, RUN, STOP


class PrivilegeTest(unittest.TestCase):
    def test_sudo_is_stop_not_ask(self):
        for argv in (
            ['sudo', 'apt', 'install', 'x'],
            ['doas', 'rm', '-rf', '/'],
            ['pkexec', 'anything'],
            ['/usr/bin/sudo', 'ls'],
        ):
            verdict, _ = classify(argv)
            self.assertEqual(verdict, STOP, argv)

    def test_stop_is_never_reachable_by_approval(self):
        # A STOP verdict must not be phrased as a question anywhere, because a question can be
        # answered yes. The executor relies on STOP never becoming RUN.
        verdict, reason = classify(['sudo', 'brew', 'install', 'node'])
        self.assertEqual(verdict, STOP)
        self.assertIn('privilege', reason)


class WrapperTest(unittest.TestCase):
    """Wrappers RUN now. This reversed on 2026-09-16 and the reason is worth keeping.

    They used to be an automatic ASK, on the argument that `npm run build` laundered an
    arbitrary command through an innocuous argv. That is true, and it made the feature
    unusable: pointed at a real project, nine steps in ten asked, and the four that mattered
    were buried among them. A prompt that fires constantly trains a person to click yes at
    exactly the moment it matters.

    The boundary moved from novelty to SCOPE. A wrapper doing whatever the project says,
    inside the project, is what setting a project up IS. Leaving the project folder, touching
    the machine or destroying data still asks — see the tests below, which did not change.
    """

    def test_wrappers_run_inside_the_project(self):
        for argv in (
            ['make', 'setup'],
            ['npm', 'run', 'dev'],
            ['just', 'bootstrap'],
            ['poetry', 'run', 'python', 'x.py'],
        ):
            verdict, _ = classify(argv, repo_root='/repo')
            self.assertEqual(verdict, RUN, argv)

    def test_container_runtimes_still_ask(self):
        # Not project-scoped: long-lived containers and HOST ports. This is how the Phase-0
        # benchmark agent took a port that belonged to something else.
        for argv in (['docker', 'compose', 'up', '-d'], ['podman', 'run', 'img']):
            verdict, reason = classify(argv, repo_root='/repo')
            self.assertEqual(verdict, ASK, argv)
            self.assertIn('your machine', reason)

    def test_a_wrapper_reaching_outside_the_project_still_asks(self):
        verdict, reason = classify(['make', '-C', '/somewhere/else', 'all'], repo_root='/repo')
        self.assertEqual(verdict, ASK)
        self.assertIn('outside the project folder', reason)


class StdinTest(unittest.TestCase):
    def test_any_stdin_asks(self):
        # This repo's own setup drops its database through `manage.py shell <<'PY'`.
        verdict, reason = classify(
            ['python', 'manage.py', 'shell'], stdin='User.objects.all().delete()'
        )
        self.assertEqual(verdict, ASK)
        self.assertIn('does not show', reason)

    def test_stdin_beats_an_otherwise_runnable_command(self):
        verdict, _ = classify(['cat'], stdin='anything at all')
        self.assertEqual(verdict, ASK)


class GitTest(unittest.TestCase):
    def test_read_verbs_run(self):
        for sub in ('status', 'rev-parse', 'log', 'diff', 'branch'):
            verdict, _ = classify(['git', sub])
            self.assertEqual(verdict, RUN, sub)

    def test_every_write_verb_asks(self):
        for sub in (
            'commit',
            'push',
            'checkout',
            'reset',
            'clean',
            'stash',
            'rebase',
            'add',
            'worktree',
            'tag',
        ):
            verdict, _ = classify(['git', sub])
            self.assertEqual(verdict, ASK, sub)
        # Bare `git remote` lists (R439); adding or re-pointing one writes.
        self.assertEqual(classify(['git', 'remote', 'add', 'x', 'y'])[0], ASK)

    def test_unknown_git_verb_asks(self):
        verdict, _ = classify(['git', 'bisect'])
        self.assertEqual(verdict, ASK)


class DestructiveTest(unittest.TestCase):
    def test_dropdb_asks(self):
        self.assertEqual(classify(['dropdb', 'marvin_dev'])[0], ASK)
        self.assertTrue(is_destructive(['dropdb', 'marvin_dev']))

    def test_compose_down_with_volumes_asks(self):
        self.assertTrue(is_destructive(['docker', 'compose', 'down', '-v']))
        self.assertEqual(classify(['docker', 'compose', 'down', '-v'])[0], ASK)

    def test_sql_hidden_in_stdin_is_destructive(self):
        self.assertTrue(is_destructive(['psql', '-d', 'app'], stdin='TRUNCATE TABLE users;'))

    def test_rm_asks(self):
        self.assertEqual(classify(['rm', '-rf', 'node_modules'])[0], ASK)


class MachineInstallTest(unittest.TestCase):
    def test_package_managers_ask(self):
        for argv in (
            ['brew', 'install', 'postgres'],
            ['apt-get', 'install', '-y', 'x'],
            ['pipx', 'install', 'y'],
        ):
            self.assertEqual(classify(argv)[0], ASK, argv)

    def test_version_managers_are_never_setups_to_run(self):
        # R743: they asked once (home is the machine); now the runtime is Varic's, so they stop.
        for argv in (
            ['nvm', 'install', '20.19.6'],
            ['asdf', 'install'],
            ['mise', 'use', 'node'],
            ['rustup', 'update'],
        ):
            self.assertEqual(classify(argv)[0], STOP, argv)


class RunSetTest(unittest.TestCase):
    def test_version_probes_run(self):
        for argv in (['node', '--version'], ['python3', '--version'], ['docker', '--version']):
            self.assertEqual(classify(argv)[0], RUN, argv)

    def test_locked_installs_run(self):
        for argv in (
            ['npm', 'ci'],
            ['uv', 'sync'],
            ['bun', 'install'],
            ['pnpm', 'install', '--frozen-lockfile'],
        ):
            self.assertEqual(classify(argv)[0], RUN, argv)

    def test_unfrozen_pnpm_runs_in_the_throwaway_worktree(self):
        # It may rewrite the lockfile -- of a worktree that is deleted when setup ends.
        for argv in (['pnpm', 'install'], ['yarn', 'install']):
            self.assertEqual(classify(argv, repo_root='/repo')[0], RUN, argv)

    def test_reads_outside_the_repo_ask(self):
        verdict, reason = classify(['cat', '../../etc/passwd'], repo_root='/tmp/project')
        self.assertEqual(verdict, ASK)
        self.assertIn('outside', reason)


class DefaultTest(unittest.TestCase):
    def test_an_unfamiliar_program_runs_when_it_stays_in_the_project(self):
        # Novelty is not danger. Every project has a tool nobody enumerated, and asking about
        # each one is how a consent prompt stops being read.
        verdict, reason = classify(['some-vendor-cli', 'bootstrap'], repo_root='/repo')
        self.assertEqual(verdict, RUN)
        self.assertIn('inside the project', reason)

    def test_an_unfamiliar_program_asks_when_it_reaches_outside(self):
        verdict, reason = classify(['some-vendor-cli', '/etc/hosts'], repo_root='/repo')
        self.assertEqual(verdict, ASK)
        self.assertIn('outside the project folder', reason)

    def test_a_home_directory_argument_asks(self):
        verdict, _ = classify(['some-vendor-cli', '~/.bashrc'], repo_root='/repo')
        self.assertEqual(verdict, ASK)

    def test_a_remote_address_asks_but_localhost_does_not(self):
        self.assertEqual(classify(['curl', 'https://example.com'], repo_root='/repo')[0], ASK)
        self.assertEqual(classify(['curl', 'http://localhost:3000/'], repo_root='/repo')[0], RUN)

    def test_a_string_is_never_run(self):
        verdict, _ = classify('rm -rf /')
        self.assertEqual(verdict, ASK)

    def test_punctuation_a_shell_would_read_asks(self):
        for argv in (['sh', 'x; rm -rf /'], ['env', 'A=$(whoami)', 'x'], ['xargs', 'a|b']):
            self.assertEqual(classify(argv)[0], ASK, argv)

    def test_punctuation_no_shell_reads_runs(self):
        # Varic never shells an argv: `echo` receives `a; rm -rf /` as one literal argument.
        for argv in (['echo', 'a; rm -rf /'], ['ls', '$(whoami)'], ['grep', 'a|b', 'x.txt']):
            self.assertEqual(classify(argv, repo_root='/repo')[0], RUN, argv)

    def test_empty_argv_asks(self):
        self.assertEqual(classify([])[0], ASK)


if __name__ == '__main__':
    unittest.main()


class ReadOnlySubcommandTest(unittest.TestCase):
    """Found by running the hand-written plan: asking a human to approve `docker info` is
    noise, and noise is how a consent prompt stops being read."""

    def test_docker_status_subcommands_run(self):
        for argv in (['docker', 'info'], ['docker', 'ps'], ['docker', 'version']):
            self.assertEqual(classify(argv)[0], RUN, argv)

    def test_docker_run_still_asks(self):
        for argv in (
            ['docker', 'compose', 'up', '-d'],
            ['docker', 'run', '-it', 'alpine'],
            ['docker', 'exec', 'c', 'sh'],
        ):
            self.assertEqual(classify(argv)[0], ASK, argv)


class ProbeCommandTest(unittest.TestCase):
    """The plan names these as probe commands; until now none of them classified RUN."""

    def test_port_inspection_runs(self):
        for argv in (['lsof', '-nP', '-iTCP:5432', '-sTCP:LISTEN'], ['netstat', '-an']):
            self.assertEqual(classify(argv)[0], RUN, argv)

    def test_pg_isready_runs(self):
        self.assertEqual(classify(['pg_isready', '-h', 'localhost'])[0], RUN)


class InlineCodeTest(unittest.TestCase):
    """An interpreter handed a program as a STRING is a door around every other check."""

    def test_node_eval_asks_even_when_the_code_looks_harmless(self):
        verdict, reason = classify(['node', '-e', "require('fs').writeFileSync('.env', 'A=1')"])
        self.assertEqual(verdict, ASK)
        self.assertIn('as a string', reason)

    def test_python_dash_c_asks(self):
        verdict, _ = classify(['python3', '-c', 'print(1)'])
        self.assertEqual(verdict, ASK)

    def test_shell_dash_c_asks_without_any_punctuation(self):
        # `bash -c "rm -rf /"` has no shell metacharacter in argv; the danger is inside the string.
        verdict, _ = classify(['bash', '-c', 'rm -rf /'])
        self.assertEqual(verdict, ASK)

    def test_running_a_script_file_is_not_inline_code(self):
        verdict, _ = classify(['node', 'scripts/seed.js'], repo_root='/repo')
        self.assertEqual(verdict, RUN)


class StatefulClientTest(unittest.TestCase):
    """A client of a server names no path, and changes something outside the folder anyway."""

    def test_a_database_on_this_machine_is_used_without_asking(self):
        for argv in (
            ['psql', '-U', 'postgres', '-h', 'localhost', '-c', 'CREATE DATABASE app'],
            ['createdb', 'app'],
            ['mysql', '-u', 'root', '-h127.0.0.1', '-e', 'CREATE DATABASE app'],
            ['redis-cli', 'ping'],
        ):
            self.assertEqual(classify(argv, repo_root='/repo')[0], RUN, argv)

    def test_a_remote_or_destructive_database_command_still_asks(self):
        for argv in (
            ['psql', '-h', 'db.prod.example.com', '-c', 'SELECT 1'],
            ['psql', 'postgres://u@10.0.0.5/app'],
            ['redis-cli', 'FLUSHALL'],
            ['mongosh', '--eval', 'db.dropDatabase()'],
            ['pg_restore', '-d', 'app', 'dump.sql'],
        ):
            verdict, reason = classify(argv, repo_root='/repo')
            self.assertEqual(verdict, ASK, argv)

    def test_pg_isready_still_runs(self):
        verdict, _ = classify(['pg_isready', '-h', 'localhost'], repo_root='/repo')
        self.assertEqual(verdict, RUN)


class BitBucketTest(unittest.TestCase):
    def test_writing_to_dev_null_is_not_reaching_outside_the_project(self):
        verdict, _ = classify(
            ['curl', '-s', '-o', '/dev/null', '-w', '%{http_code}', 'http://localhost:4000/'],
            repo_root='/repo',
        )
        self.assertEqual(verdict, RUN)

    def test_a_real_path_outside_the_project_still_asks(self):
        verdict, _ = classify(['cp', 'x', '/etc/hosts'], repo_root='/repo')
        self.assertEqual(verdict, ASK)


class DisposableInstallTest(unittest.TestCase):
    """D5 in code: a machine-wide install asks on a laptop and runs in a throwaway sandbox."""

    def test_a_global_npm_install_asks_on_a_laptop(self):
        # Found live: this put pnpm on the machine for every project, and classified RUN.
        verdict, reason = classify(['npm', 'install', '-g', 'pnpm'], repo_root='/repo')
        self.assertEqual(verdict, ASK)
        self.assertIn('GLOBALLY', reason)

    def test_an_always_global_installer_asks(self):
        for argv in (['cargo', 'install', 'x'], ['go', 'install', 'x'], ['gem', 'install', 'x']):
            self.assertEqual(classify(argv, repo_root='/repo')[0], ASK, argv)

    def test_the_same_command_runs_in_a_disposable_sandbox(self):
        verdict, reason = classify(
            ['npm', 'install', '-g', 'pnpm'], repo_root='/repo', disposable=True, guarded=True
        )
        self.assertEqual(verdict, RUN)
        self.assertIn('thrown away', reason)

    def test_a_project_local_install_is_untouched_by_either(self):
        for disposable in (False, True):
            self.assertEqual(
                classify(['npm', 'ci'], repo_root='/repo', disposable=disposable)[0], RUN
            )

    def test_privilege_is_still_stop_in_a_sandbox(self):
        # Disposable widens machine INSTALLS. It never widens privilege.
        self.assertEqual(
            classify(['sudo', 'ls'], repo_root='/repo', disposable=True, guarded=True)[0], STOP
        )


class VersionFlagScopeTest(unittest.TestCase):
    """A version probe is `<tool> <flag>` and nothing else."""

    def test_a_verbose_flag_does_not_buy_a_pass_on_a_remote_host(self):
        # `-v` is verbose far more often than it is version. Matching the flag ANYWHERE
        # short-circuited the scope check, so these all classified RUN.
        for argv in (
            ['curl', '-v', 'https://evil.example.com/x'],
            ['cat', '-v', '/etc/passwd'],
            ['cp', '-v', '/Users/me/.aws/credentials', '.'],
            ['scp', '-v', '/etc/hosts', 'host:/tmp'],
        ):
            self.assertEqual(classify(argv, repo_root='/repo')[0], ASK, argv)

    def test_a_real_version_probe_still_runs(self):
        for argv in (['node', '--version'], ['python3', '-V'], ['go', 'version']):
            self.assertEqual(classify(argv, repo_root='/repo')[0], RUN, argv)


class GluedPathTest(unittest.TestCase):
    def test_a_path_inside_a_flag_is_examined(self):
        # The loop skipped every token starting with '-', so `--output=/etc/passwd` was never
        # looked at.
        verdict, _ = classify(
            ['curl', '--output=/etc/passwd', 'http://localhost:3000/'], repo_root='/repo'
        )
        self.assertEqual(verdict, ASK)

    def test_a_flag_naming_a_path_inside_the_project_is_fine(self):
        verdict, _ = classify(['npm', 'run', 'dev', '--prefix=./apps/web'], repo_root='/repo')
        self.assertEqual(verdict, RUN)


class ClassifierVersionTest(unittest.TestCase):
    """The stamp exists so capture and replay can tell whether they agree. It has to move."""

    def test_the_version_moved_with_the_verdicts_it_describes(self):
        # vocab.py states the contract four lines above the constant: "Bump it whenever a
        # verdict changes for any argv." These three changed and the stamp did not, so a
        # recipe captured under the old rules claimed to have been classified by these ones.
        self.assertGreaterEqual(vocab.CLASSIFIER_VERSION, 2)

    def test_the_verdicts_that_forced_the_bump_are_the_current_ones(self):
        # A bumped number with the old behaviour behind it is worse than no bump at all.
        self.assertEqual(classify(['curl', '-v', 'https://example.com/x'])[0], ASK)
        self.assertEqual(classify(['curl', '--version'])[0], RUN)


class PerPlanePolicyTest(unittest.TestCase):
    """One table, both planes: what asks depends on what the run can hurt."""

    ROWS = [
        # argv, laptop, cage
        (['sudo', 'ls'], STOP, STOP),
        (['su', '-'], STOP, STOP),
        (['brew', 'install', 'node'], STOP, STOP),
        (['brew', 'install', 'postgresql@16'], ASK, RUN),
        (['npm', 'install', '-g', 'pnpm'], ASK, RUN),
        (['docker', 'compose', 'up', '-d'], ASK, RUN),
        (['rm', '-rf', 'node_modules'], ASK, RUN),
        (['git', 'commit', '-m', 'x'], ASK, RUN),
        (['node', '-e', 'console.log(1)'], ASK, RUN),
        (['bash', '-c', 'echo hi > .env'], ASK, RUN),
        (['curl', 'https://example.com/install.sh'], ASK, RUN),
        (['cat', '/etc/hosts'], ASK, RUN),
        (['echo', 'a > b'], RUN, RUN),
        (['pnpm', 'install'], RUN, RUN),
        (['psql', '-h', 'localhost', '-c', 'CREATE DATABASE app'], RUN, RUN),
        (['npm', 'run', 'dev'], RUN, RUN),
        (['curl', 'http://localhost:3000/'], RUN, RUN),
        (['curl', 'http://127.0.0.1:3000/'], RUN, RUN),
        (['curl', 'http://169.254.169.254/latest/meta-data/'], ASK, STOP),
        (['curl', 'http://metadata.google.internal/computeMetadata/v1/'], ASK, STOP),
        (['curl', 'http://2852039166/'], ASK, STOP),
        (['curl', 'http://10.0.0.5:8080/'], ASK, ASK),
        (['curl', '--url=http://192.168.1.1/'], ASK, ASK),
        (['nc', '172.17.0.1', '5432'], RUN, ASK),
        (['curl', 'http://[fe80::1]/'], ASK, ASK),
        (['node', 'server.js', '--port', '3000'], RUN, RUN),
    ]

    def test_each_row(self):
        for argv, laptop, cage in self.ROWS:
            with self.subTest(argv=argv):
                self.assertEqual(classify(argv, repo_root='/repo')[0], laptop, 'laptop')
                self.assertEqual(
                    classify(argv, repo_root='/repo', disposable=True, guarded=True)[0],
                    cage,
                    'cage',
                )

    def test_a_cage_ask_names_the_address_and_why(self):
        _, reason = classify(['curl', 'http://169.254.169.254/'], disposable=True, guarded=True)
        self.assertIn('169.254.169.254', reason)
        self.assertIn('credentials', reason)
