"""Shared fixture for the install.sh tests (test_selfhost_install*.py): the stubbed host.

Hermetic: VARIC_ROOT points every path (/etc, /opt, /proc/meminfo, /usr/local/bin) into a temp
dir, docker/systemctl/curl/uname/id/df/flock are stubs on PATH, and the release bundle's `varic`
CLI is a stub that logs how it was handed over to. `Install` here holds the helpers only; the
tests subclass it from two modules so each stays under the file ceiling. Not a test module by
name on purpose: unittest discovery never loads it on its own.
"""

import importlib.util
import os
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
    'searxng': 'searxng/searxng',
}
TAGS = {name: tag for name, (_, tag) in pin.third_party().items()}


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
    case "$*" in
      *RootFS*) printf '%s\n' $IMAGE_LAYERS; echo ;;
      *.Id*) id="$(awk -v r="$last" '$1 == r { print $2 }' "${STUB_IDS:-/dev/null}")"; echo "${id:-$IMAGE_ID}" ;;
    esac ;;
  "image ls") cat "${STUB_IMAGES:-/dev/null}" ;;
  "load -i"*) printf '%s\n' $LOADS >>"$STUB_PRESENT" ;;
  "login "*) cat >"$STUB_LOG.login"; echo "login-config $DOCKER_CONFIG" >>"$STUB_LOG"
    [ -z "${LOGIN_RC:-}" ] || { rm -f "$STUB_LOG.login"; exit 1; } ;;
  "pull "*) echo "pull-config $DOCKER_CONFIG" >>"$STUB_LOG"
    case "${PULL_RC:-0}" in 0) ;; auth) [ -f "$STUB_LOG.login" ] || exit 1 ;; *) exit 1 ;; esac
    echo "$2" >>"$STUB_PRESENT" ;;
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
        full = {k: v for k, v in full.items() if v is not None}  # None = unset it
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
