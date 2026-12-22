"""infra/selfhost/install.sh (get.varic.ai) under a stubbed host. R679: the one command installs
from ready-made images pinned by digest, the same command later updates, and a box on the same
machine follows the RAM rule. The images, the registry and the loaded tars: test_selfhost_install_images.py.

    python3 -m unittest discover -s infra/scripts/tests -p 'test_selfhost_install*.py'
"""

import os
import re
import subprocess
import unittest

import selfhost_install_base as base
from selfhost_install_base import INSTALL, SH, release


class Install(base.Install):
    # ── fresh install ──
    def test_r679_fresh_install_pins_every_image_and_hands_over_to_setup(self):
        self.have('0.3.0')
        r = self.run_install('0.3.0', '--domain', 'varic.example.com', '--email', 'ops@example.com')
        self.assertEqual(r.returncode, 0, r.stderr)
        compose = self.compose('0.3.0')
        self.assertTrue(compose.startswith('name: varic\n'))
        for img in release('1').values():
            self.assertIn(f'image: {img["repo"]}@{img["digest"]}', compose)
        for line in re.findall(r'(?m)^\s*image: .*$', compose):
            self.assertRegex(line, r'@sha256:[0-9a-f]{64}$', 'postgres and redis too')
        self.assertNotIn('VARIC_VERSION', compose)
        self.assertNotRegex(compose, r'(?m)^\s+build:')
        opt = os.path.join(self.root, 'opt', 'varic')
        self.assertEqual(
            os.readlink(os.path.join(opt, 'current')), os.path.join(opt, 'releases', '0.3.0')
        )
        self.assertEqual(
            os.readlink(os.path.join(opt, 'releases', '0.3.0', '.env.prod')),
            os.path.join(self.root, 'etc', 'varic', 'varic.env'),
        )
        self.assertEqual(
            os.readlink(os.path.join(self.root, 'usr', 'local', 'bin', 'varic')),
            os.path.join(opt, 'current', 'infra', 'selfhost', 'varic'),
        )
        self.assertEqual(
            self.varic_line(),
            ['VARIC 0.3.0 _setup --domain varic.example.com --email ops@example.com --box 1'],
        )
        self.assertNotIn('docker pull', self.calls(), 'the digests were already here')
        self.assertNotIn('docker login', self.calls())

    def test_r679_an_unpinned_script_refuses(self):
        r = self.run_install('0.3.0', '--trial', script=INSTALL)
        self.assertEqual(r.returncode, 1)
        self.assertIn('pins no release', r.stderr)

    def test_r679_a_cut_short_download_runs_nothing(self):
        with open(self.script('0.3.0')) as fh:
            text = fh.read()
        cut = os.path.join(self.dir, 'cut.sh')
        with open(cut, 'w') as fh:
            fh.write(text[: text.index('  mkdir -p "$OPT/releases"')])
        r = self.run_install('0.3.0', '--trial', script=cut)
        self.assertNotEqual(r.returncode, 0)
        self.assertEqual(self.calls(), '')

    def test_r679_help_works_piped(self):
        r = subprocess.run(
            [SH, '-s', '--', '--help'],
            stdin=open(self.script('0.3.0')),
            capture_output=True,
            text=True,
        )
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn('--registry-token-file', r.stdout)

    def test_r679_a_bundle_of_another_version_refuses(self):
        self.have('0.3.0')
        r = self.run_install('0.3.0', '--trial', script=self.script('0.3.1'))
        self.assertEqual(r.returncode, 1)
        self.assertIn('not the pinned 0.3.1', r.stderr)

    def test_r679_unsupported_host_refuses(self):
        with open(os.path.join(self.root, 'etc', 'os-release'), 'w') as fh:
            fh.write('ID=fedora\nVERSION_ID=40\n')
        r = self.run_install('0.3.0', '--trial')
        self.assertEqual(r.returncode, 1)
        self.assertIn('Ubuntu 22.04 / 24.04 / 26.04', r.stderr)

    def test_r679_arm64_is_supported(self):
        self.have('0.3.0')
        self.assertEqual(self.run_install('0.3.0', '--trial', ARCH_M='aarch64').returncode, 0)

    # ── a first install that stopped part-way ──
    def test_r679_a_failed_first_install_is_finished_by_the_same_command(self):
        self.have('0.3.0')
        r = self.run_install('0.3.0', '--trial', SETUP_FAILS='1')
        self.assertEqual(r.returncode, 1)
        os.makedirs(os.path.join(self.root, 'etc', 'varic'), exist_ok=True)
        open(os.path.join(self.root, 'etc', 'varic', 'varic.env'), 'w').close()
        r = self.run_install('0.3.0')
        self.assertEqual(r.returncode, 1)
        self.assertIn('did not finish', r.stderr)
        r = self.run_install('0.3.0', '--trial')
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(self.varic_line()[-1], 'VARIC 0.3.0 _setup --trial --box 1')

    # ── the same command again = update ──
    def test_r679_rerun_with_a_newer_release_updates(self):
        self.installed()
        self.have('0.3.1', tag='2')
        r = self.run_install('0.3.1', tag='2')
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(self.varic_line()[-1], 'VARIC 0.3.1 _apply')
        opt = os.path.join(self.root, 'opt', 'varic')
        self.assertEqual(
            os.readlink(os.path.join(opt, 'current')),
            os.path.join(opt, 'releases', '0.3.0'),
            '`current` moves only once the new release is healthy (varic _apply)',
        )
        self.assertIn(release('2', '0.3.1')['varic-web']['digest'], self.compose('0.3.1'))

    def test_r679_an_older_release_is_refused(self):
        self.installed('0.3.1')
        self.have('0.3.0', tag='2')
        r = self.run_install('0.3.0', tag='2')
        self.assertEqual(r.returncode, 1)
        self.assertIn('varic rollback', r.stderr)
        self.assertFalse(
            os.path.exists(os.path.join(self.root, 'opt', 'varic', 'releases', '0.3.0'))
        )

    # ── uat builds: x.y.z-uat.N is its own release; its bundle and its directory say the build ──
    def uat_build(self, build, tag):
        self.have(build, tag=tag)
        return self.run_install(build, tag=tag, script=self.script(build, tag=tag))

    def test_a_uat_build_refuses_a_bundle_that_names_only_its_version(self):
        self.have('0.3.1-uat.1', tag='2')
        r = self.run_install(
            '0.3.1', '--trial', tag='2', script=self.script('0.3.1-uat.1', tag='2')
        )
        self.assertEqual(r.returncode, 1)
        self.assertIn('is version 0.3.1, not the pinned 0.3.1-uat.1', r.stderr)

    def test_a_uat_build_installs_as_its_own_release(self):
        self.installed()
        r = self.uat_build('0.3.1-uat.1', '2')
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(self.varic_line()[-1], 'VARIC 0.3.1-uat.1 _apply')
        d = os.path.join(self.root, 'opt', 'varic', 'releases', '0.3.1-uat.1')
        with open(os.path.join(d, 'VERSION')) as fh:
            self.assertEqual(fh.read().strip(), '0.3.1-uat.1')

    def test_the_next_build_and_its_release_update_and_an_earlier_build_is_refused(self):
        self.installed()
        self.assertEqual(self.uat_build('0.3.1-uat.2', '2').returncode, 0)
        os.symlink(
            os.path.join(self.root, 'opt', 'varic', 'releases', '0.3.1-uat.2'),
            os.path.join(self.root, 'opt', 'varic', 'current.new'),
        )
        os.replace(
            os.path.join(self.root, 'opt', 'varic', 'current.new'),
            os.path.join(self.root, 'opt', 'varic', 'current'),
        )
        self.assertEqual(self.uat_build('0.3.1-uat.10', '3').returncode, 0)
        r = self.uat_build('0.3.1-uat.1', '4')
        self.assertEqual(r.returncode, 1)
        self.assertIn('varic rollback', r.stderr)
        self.have('0.3.1', tag='5')
        self.assertEqual(
            self.run_install('0.3.1', tag='5').returncode, 0, 'x.y.z is above its builds'
        )

    def test_r679_rerun_on_the_same_release_only_makes_sure_it_runs(self):
        self.installed()
        r = self.run_install('0.3.0')
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(self.varic_line()[-1], 'VARIC 0.3.0 _ensure')

    def test_r679_same_release_under_a_symlinked_opt_is_never_restaged(self):
        real = os.path.join(self.dir, 'realopt')
        os.makedirs(real)
        os.symlink(real, os.path.join(self.root, 'opt'))
        self.installed()
        r = self.run_install('0.3.0')
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(self.varic_line()[-1], 'VARIC 0.3.0 _ensure')
        self.assertNotIn('docker create', self.calls().split('VARIC 0.3.0 _setup')[1])

    def test_r679_update_takes_no_setup_options(self):
        self.installed()
        r = self.run_install('0.3.0', '--domain', 'x.example.com', '--email', 'a@b.c')
        self.assertEqual(r.returncode, 1)
        self.assertIn('varic set-domain', r.stderr)

    # ── a box on this machine: the RAM rule ──
    def test_r679_box_prompt_defaults_to_yes_with_8_gb(self):
        self.have('0.3.0')
        r = self.run_install('0.3.0', '--trial', tty='\n')
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn('Run a worker on this machine too? [Y/n]', r.stderr)
        self.assertIn('varic worker add', r.stderr)
        self.assertTrue(self.varic_line()[-1].endswith('--box 1'))

    def test_r679_box_prompt_under_8_gb_defaults_to_no_and_says_why(self):
        self.have('0.3.0')
        self.mem(6)
        r = self.run_install('0.3.0', '--trial', tty='\n')
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn('[y/N]', r.stderr)
        self.assertIn('a worker here too needs 8 GB', r.stderr)
        self.assertIn('varic worker add', r.stdout)
        self.assertTrue(self.varic_line()[-1].endswith('--box 0'))

    def test_r679_no_terminal_means_a_box_unless_no_box(self):
        self.have('0.3.0')
        r = self.run_install('0.3.0', '--trial')
        self.assertTrue(self.varic_line()[-1].endswith('--box 1'), r.stderr)

    def test_r679_no_box_skips_it(self):
        self.have('0.3.0')
        r = self.run_install('0.3.0', '--trial', '--no-box', FREE_KB=str(20 * 1048576))
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertTrue(self.varic_line()[-1].endswith('--box 0'))

    def test_no_worker_is_no_box(self):
        self.have('0.3.0')
        r = self.run_install('0.3.0', '--trial', '--no-worker', FREE_KB=str(20 * 1048576))
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertTrue(self.varic_line()[-1].endswith('--box 0'))

    def test_worker_is_box_even_under_8_gb(self):
        self.have('0.3.0')
        self.mem(6)
        r = self.run_install('0.3.0', '--trial', '--worker', FREE_KB=str(40 * 1048576))
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertTrue(self.varic_line()[-1].endswith('--box 1'))

    def test_r679_no_terminal_under_8_gb_skips_the_box_with_the_reason(self):
        self.have('0.3.0')
        self.mem(6)
        r = self.run_install('0.3.0', '--trial')
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn('no worker on this machine', r.stderr)
        self.assertTrue(self.varic_line()[-1].endswith('--box 0'))

    def test_r679_under_4_gb_refuses(self):
        self.mem(2)
        r = self.run_install('0.3.0', '--trial')
        self.assertEqual(r.returncode, 1)
        self.assertIn('needs 4 GB RAM', r.stderr)

    def test_r679_asks_for_the_domain_when_given_nothing(self):
        self.have('0.3.0')
        r = self.run_install('0.3.0', tty='varic.example.com\nops@example.com\n\nn\n')
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(
            self.varic_line()[-1],
            'VARIC 0.3.0 _setup --domain varic.example.com --email ops@example.com --box 0',
        )

    # ── the first workspace's name ──
    def test_asks_for_the_workspace_name_showing_the_default(self):
        self.have('0.3.0')
        r = self.run_install('0.3.0', tty="varic.example.com\nops@example.com\nDana's Team\nn\n")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("Name for your workspace (empty = ops's workspace):", r.stderr)
        self.assertEqual(
            self.varic_line()[-1],
            'VARIC 0.3.0 _setup --domain varic.example.com --email ops@example.com'
            " --workspace-name Dana's Team --box 0",
        )

    def test_a_trial_asked_for_at_the_prompt_is_asked_the_workspace_name_too(self):
        self.have('0.3.0')
        r = self.run_install('0.3.0', tty='\nAcme\nn\n')
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("(empty = admin's workspace)", r.stderr)
        self.assertEqual(
            self.varic_line()[-1], 'VARIC 0.3.0 _setup --trial --workspace-name Acme --box 0'
        )

    def test_workspace_name_flag_reaches_setup_whole_and_is_not_asked_again(self):
        self.have('0.3.0')
        r = self.run_install(
            '0.3.0', '--trial', '--workspace-name', "Dana's  Team", '--no-worker', tty=''
        )
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertNotIn('Name for your workspace', r.stderr)
        self.assertEqual(
            self.varic_line()[-1],
            "VARIC 0.3.0 _setup --trial --workspace-name Dana's  Team --box 0",
        )

    def test_a_workspace_name_alone_still_asks_for_the_domain_email_and_worker(self):
        self.have('0.3.0')
        r = self.run_install(
            '0.3.0', '--workspace-name', 'Acme', tty='varic.example.com\nops@example.com\nn\n'
        )
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn('Domain for this server', r.stderr)
        self.assertIn('Run a worker on this machine too?', r.stderr)
        self.assertNotIn('Name for your workspace', r.stderr)
        self.assertEqual(
            self.varic_line()[-1],
            'VARIC 0.3.0 _setup --domain varic.example.com --email ops@example.com'
            ' --workspace-name Acme --box 0',
        )

    def test_an_empty_workspace_name_keeps_the_default_without_asking(self):
        self.have('0.3.0')
        r = self.run_install('0.3.0', '--workspace-name', '', tty='\nn\n')
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertNotIn('Name for your workspace', r.stderr)
        self.assertEqual(self.varic_line()[-1], 'VARIC 0.3.0 _setup --trial --box 0')

    def test_the_default_shown_is_the_name_that_will_be_made(self):
        self.have('0.3.0')
        r = self.run_install('0.3.0', tty='varic.example.com\nOps.Team+x@Example.com\n\nn\n')
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("(empty = ops.team+x's workspace)", r.stderr)

    def test_a_workspace_name_on_an_installed_server_is_refused_like_any_setup_option(self):
        self.installed()
        r = self.run_install('0.3.0', '--workspace-name', 'Acme')
        self.assertEqual(r.returncode, 1)
        self.assertIn('takes no setup options', r.stderr)

    def test_help_names_the_workspace_name_option(self):
        r = self.run_install('0.3.0', '--help')
        self.assertIn('--workspace-name', r.stdout)


if __name__ == '__main__':
    unittest.main()
