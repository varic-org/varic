"""infra/selfhost/install.sh (get.varic.ai) under a stubbed host. R679: the one command installs
from ready-made images pinned by digest, the same command later updates, a box on the same
machine follows the RAM rule, and a registry token never reaches the output or a command line.

Hermetic: VARIC_ROOT points every path (/etc, /opt, /proc/meminfo, /usr/local/bin) into a temp
dir, docker/systemctl/curl/uname/id/df/flock are stubs on PATH, and the release bundle's `varic`
CLI is a stub that logs how it was handed over to.

    python3 -m unittest discover -s infra/scripts/tests -p test_selfhost_install.py
"""

import importlib.util
import os
import re
import shutil
import subprocess
import tempfile
import unittest

from selfhost_harness import ROOT

_spec = importlib.util.spec_from_file_location(
    'pin', os.path.join(ROOT, 'infra', 'get-varic', 'pin.py')
)
pin = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(pin)

INSTALL = os.path.join(ROOT, 'infra', 'selfhost', 'install.sh')
LAYERS = ['sha256:aaa', 'sha256:bbb']
CFG = 'sha256:' + 'c' * 64
SH = shutil.which('dash') or 'sh'  # what `curl | sh` runs on Ubuntu
TOKEN = 'ghp_SECRETtoken0123456789'
IMAGES = {
    'varic-backend': 'ghcr.io/varic-org/varic-backend',
    'varic-renderer': 'ghcr.io/varic-org/varic-renderer',
    'varic-web': 'ghcr.io/varic-org/varic-web',
    'postgres': 'postgres',
    'redis': 'redis',
}
TAGS = {'postgres': '16', 'redis': '7-alpine'}


def release(tag, version='0.3.0'):
    plat = {'layers': pin.layers_hash(LAYERS), 'ids': [CFG, 'sha256:' + 'd' * 64]}
    return {
        n: {
            'repo': repo,
            'tag': TAGS.get(n, version),
            'digest': f'sha256:{tag}{i}'.ljust(71, '0'),
            'platforms': {'amd64': plat, 'arm64': {'layers': 'e' * 64, 'ids': [CFG]}},
        }
        for i, (n, repo) in enumerate(IMAGES.items())
    }


DOCKER = r"""#!/bin/bash
printf 'docker %s\n' "$*" >>"$STUB_LOG"
present() { grep -qxF -- "$1" "$STUB_PRESENT" 2>/dev/null; }
last="${@: -1}"
case "$1 $2" in
  "image inspect")
    present "$last" || exit 1
    case "$*" in *RootFS*) printf '%s\n' $IMAGE_LAYERS; echo ;; *.Id*) echo "$IMAGE_ID" ;; esac ;;
  "load -i"*) printf '%s\n' $LOADS >>"$STUB_PRESENT" ;;
  "login "*) cat >"$STUB_LOG.login"; echo "login-config $DOCKER_CONFIG" >>"$STUB_LOG" ;;
  "pull "*) echo "pull-config $DOCKER_CONFIG" >>"$STUB_LOG"; [ "${PULL_RC:-0}" = 0 ] || exit 1; echo "$2" >>"$STUB_PRESENT" ;;
  "tag "*) echo "$3" >>"$STUB_PRESENT" ;;
  "create "*) echo c1d ;;
  "cp "*) cp -R "$BUNDLE/." "$3" ;;
  "compose version") echo 2.30.0 ;;
esac
exit 0
"""

VARIC = r"""#!/bin/bash
printf 'VARIC %s %s\n' "$(basename "$(cd "$(dirname "$0")/../.." && pwd)")" "$*" >>"$STUB_LOG"
env >"$STUB_LOG.env"
[ "$1" != _setup ] || [ -n "${SETUP_FAILS:-}" ] || : >"$VARIC_ROOT/opt/varic/.installed"
[ -z "${SETUP_FAILS:-}" ]
"""


class Install(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = os.path.realpath(tmp.name)
        self.root = os.path.join(self.dir, 'root')
        for d in ('etc', 'proc'):
            os.makedirs(os.path.join(self.root, d))
        with open(os.path.join(self.root, 'etc', 'os-release'), 'w') as fh:
            fh.write('ID=ubuntu\nVERSION_ID="24.04"\n')
        self.mem(16)
        self.bin = os.path.join(self.dir, 'bin')
        os.mkdir(self.bin)
        self.log = os.path.join(self.dir, 'calls.log')
        self.present = os.path.join(self.dir, 'present')
        open(self.log, 'w').close()
        open(self.present, 'w').close()
        for name, body in {
            'docker': DOCKER,
            'systemctl': '#!/bin/sh\necho "systemctl $*" >>"$STUB_LOG"\n',
            'uname': '#!/bin/sh\necho "${ARCH_M:-x86_64}"\n',
            'id': '#!/bin/sh\necho 0\n',
            'flock': '#!/bin/sh\nexit 0\n',
            'sha256sum': '#!/bin/sh\nshasum -a 256 "$@"\n',
            'df': '#!/bin/sh\nprintf "F 1 1 A C M\\n/dev/x 1 1 %s 1%% /\\n" "${FREE_KB:-104857600}"\n',
            'curl': '#!/bin/sh\necho "curl $*" >>"$STUB_LOG"; exit 1\n',
        }.items():
            path = os.path.join(self.bin, name)
            with open(path, 'w') as fh:
                fh.write(body)
            os.chmod(path, 0o755)

    def mem(self, gb):
        with open(os.path.join(self.root, 'proc', 'meminfo'), 'w') as fh:
            fh.write(f'MemTotal: {int(gb * 1024 * 1024 * 0.96)} kB\nSwapTotal: 0 kB\n')

    def bundle(self, version):
        b = os.path.join(self.dir, f'bundle-{version}')
        shutil.rmtree(b, ignore_errors=True)
        os.makedirs(os.path.join(b, 'infra', 'selfhost'))
        shutil.copy(os.path.join(ROOT, 'docker-compose.prod.yml'), b)
        with open(os.path.join(b, 'VERSION'), 'w') as fh:
            fh.write(version + '\n')
        with open(os.path.join(b, 'infra', 'selfhost', 'varic'), 'w') as fh:
            fh.write(VARIC)
        os.makedirs(os.path.join(b, 'infra', 'scripts', 'selfhost'))
        with open(os.path.join(b, 'infra', 'scripts', 'selfhost', 'verify_images.sh'), 'w') as fh:
            fh.write(
                'echo "VERIFY $1 user=$VARIC_REGISTRY_USER" >>"$STUB_LOG"; exit "${VERIFY_RC:-0}"\n'
            )
        return b

    def script(self, version, tag='1'):
        path = os.path.join(self.dir, f'install-{version}.sh')
        with open(INSTALL) as fh:
            text = pin.render(fh.read(), version, release(tag, version))
        with open(path, 'w') as fh:
            fh.write(text)
        return path

    def have(self, version, tag='1'):
        with open(self.present, 'a') as fh:
            for img in release(tag, version).values():
                fh.write(f'{img["repo"]}@{img["digest"]}\n')

    def run_install(self, version, *args, tag='1', tty=None, script=None, **env):
        full = {
            'PATH': f'{self.bin}:/usr/bin:/bin',
            'HOME': self.dir,
            'TMPDIR': self.dir,
            'STUB_LOG': self.log,
            'STUB_PRESENT': self.present,
            'VARIC_ROOT': self.root,
            'BUNDLE': self.bundle(version),
            'VARIC_TTY': os.path.join(self.dir, 'no-tty'),
            **env,
        }
        if tty is not None:
            full['VARIC_TTY'] = os.path.join(self.dir, 'tty')
            with open(full['VARIC_TTY'], 'w') as fh:
                fh.write(tty)
        return subprocess.run(
            [SH, script or self.script(version, tag), *args],
            env=full,
            capture_output=True,
            text=True,
            timeout=60,
        )

    def calls(self):
        with open(self.log) as fh:
            return fh.read()

    def compose(self, version):
        p = os.path.join(self.root, 'opt', 'varic', 'releases', version, 'docker-compose.prod.yml')
        with open(p) as fh:
            return fh.read()

    def varic_line(self):
        return [ln for ln in self.calls().splitlines() if ln.startswith('VARIC ')]

    def installed(self, version='0.3.0'):
        self.have(version)
        self.assertEqual(self.run_install(version, '--trial').returncode, 0)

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
        r = self.run_install('0.3.0', tty='varic.example.com\nops@example.com\nn\n')
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(
            self.varic_line()[-1],
            'VARIC 0.3.0 _setup --domain varic.example.com --email ops@example.com --box 0',
        )

    # ── private images: the token ──
    def assert_token_hidden(self, r):
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertNotIn(TOKEN, r.stdout + r.stderr)
        log = self.calls()
        self.assertNotIn(TOKEN, log, 'never on a command line')
        with open(self.log + '.login') as fh:
            self.assertEqual(fh.read().strip(), TOKEN, 'docker login got it on stdin')
        with open(self.log + '.env') as fh:
            self.assertNotIn(TOKEN, fh.read(), 'not handed on to varic')
        self.assertIn('docker login ghcr.io -u varic --password-stdin', log)
        cfg = re.search(r'login-config (\S+)', log).group(1)
        self.assertTrue(
            cfg.startswith(os.path.join(self.dir, 'varic-registry.')), 'a throwaway config'
        )
        self.assertIn(f'pull-config {cfg}', log)
        self.assertFalse(os.path.exists(cfg), 'removed before the hand-over')
        self.assertNotIn('docker logout', log, "root's own ghcr.io login is never touched")
        for img in release('1').values():
            self.assertIn(img['digest'], log)

    def test_r679_token_file_is_used_and_never_echoed(self):
        f = os.path.join(self.dir, 'token')
        with open(f, 'w') as fh:
            fh.write(TOKEN + '\n')
        self.assert_token_hidden(self.run_install('0.3.0', '--trial', '--registry-token-file', f))

    def test_r679_token_from_the_environment_is_never_echoed(self):
        self.assert_token_hidden(self.run_install('0.3.0', '--trial', VARIC_REGISTRY_TOKEN=TOKEN))

    def test_r679_token_prompt_is_hidden_and_never_echoed(self):
        r = self.run_install(
            '0.3.0', '--trial', '--no-box', tty=TOKEN + '\n', FREE_KB=str(20 * 1048576)
        )
        self.assertIn('not shown', r.stderr)
        self.assert_token_hidden(r)

    def test_r679_pulled_images_must_pass_signature_verification(self):
        r = self.run_install('0.3.0', '--trial')
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn('VERIFY 0.3.0 user=varic', self.calls())
        r = self.run_install('0.3.1', tag='2', VERIFY_RC='1')
        self.assertEqual(r.returncode, 1)
        self.assertIn('failed signature verification', r.stderr)
        self.assertFalse(
            os.path.exists(os.path.join(self.root, 'opt', 'varic', 'releases', '0.3.1'))
        )

    def test_r679_a_failed_pull_says_how_to_get_the_images(self):
        r = self.run_install('0.3.0', '--trial', PULL_RC='1')
        self.assertEqual(r.returncode, 1)
        self.assertIn('--images-from', r.stderr)
        self.assertNotIn('docker login', self.calls(), 'no token, no login: public images')

    # ── images loaded from docker save tars ──
    def load(self, **env):
        d = os.path.join(self.dir, 'imgs')
        os.mkdir(d)
        open(os.path.join(d, 'varic.tar'), 'w').close()
        loads = ' '.join(f'{img["repo"]}:{img["tag"]}' for img in release('1').values())
        return d, self.run_install('0.3.0', '--trial', '--images-from', d, LOADS=loads, **env)

    def test_r679_loaded_image_without_digest_is_accepted_by_its_id_and_layers(self):
        d, r = self.load(IMAGE_LAYERS=' '.join(LAYERS), IMAGE_ID=CFG)
        self.assertEqual(r.returncode, 0, r.stderr)
        log = self.calls()
        self.assertIn(f'docker load -i {d}/varic.tar', log)
        self.assertNotIn('docker pull', log)
        h = pin.layers_hash(LAYERS)[:12]
        self.assertIn(f'image: varic.local/varic-web:0.3.0-{h}', self.compose('0.3.0'))
        self.assertIn(f'image: varic.local/postgres:16-{h}', self.compose('0.3.0'))
        self.assertIn('signatures were not verified', r.stderr)
        self.assertNotIn('VERIFY', log)

    def test_r679_loaded_image_with_other_layers_is_not_trusted(self):
        _, r = self.load(IMAGE_LAYERS='sha256:evil', IMAGE_ID=CFG)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn('is not the pinned one', r.stderr)
        self.assertIn('docker pull ghcr.io/varic-org/varic-web@sha256:', self.calls())

    def test_r679_loaded_image_with_another_id_is_not_trusted(self):
        _, r = self.load(IMAGE_LAYERS=' '.join(LAYERS), IMAGE_ID='sha256:' + 'f' * 64)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn('docker pull ghcr.io/varic-org/varic-web@sha256:', self.calls())


class Render(unittest.TestCase):
    def test_r679_render_fills_the_one_marker(self):
        with open(INSTALL) as fh:
            out = pin.render(fh.read(), '0.3.0', release('1'))
        self.assertNotIn(pin.MARK, out)
        self.assertIn("VARIC_VERSION='0.3.0'", out)
        img = release('1')['varic-backend']
        self.assertIn(f'varic-backend {img["repo"]} 0.3.0 {img["digest"]} amd64.layers=', out)
        self.assertIn(f'amd64.id={CFG},', out)


if __name__ == '__main__':
    unittest.main()
