"""Shared fixture for the release.sh tests (test_selfhost_release.py, test_selfhost_setup.py):
two release directories under a temp VARIC_ROOT and a stubbed host, where every docker call logs
the release it ran from. `Release` here holds the helpers only; the tests subclass it from two
modules so each stays under the file ceiling. Not a test module by name on purpose: unittest
discovery never loads it on its own.
"""

import os
import shutil
import subprocess
import tempfile
import unittest

from selfhost_harness import CURL, DF, DOCKER, ROOT

RELEASE_DOCKER = DOCKER.replace(
    """printf '%s\\n' "$*" >>"$STUB_LOG"\n""",
    """printf '%s| %s\\n' "$(basename "$PWD")" "$*" >>"$STUB_LOG"\ncase "$*" in *"nginx -t"*) [ "${NGINX_RC:-0}" = 0 ] || exit 1 ;; esac\n""",
    1,
)
assert RELEASE_DOCKER != DOCKER

SOURCED = (
    'set -euo pipefail; REPO_DIR="$PWD"; export VARIC_BACKUP_DIR="$VARIC_ROOT/var/lib/varic/backups"\n'
    'for f in lib env preflight tls backup trial release; do . infra/scripts/selfhost/$f.sh; done\n'
    'SELF=varic\n'
    'renderer_check() { echo "renderer_check" >>"$STUB_LOG"; }\n'
)

SETUP_FAKES = (
    ''.join(
        f'{f}() {{ echo "{f}${{*:+ $*}}" >>"$STUB_LOG"; }}\n'
        for f in (
            'install_deps require_compose ensure_memory require_ports_free check_dns migrate ensure_cert'
            ' install_varic_backup_timer box_script_check box_add mkdir'
        ).split()
    )
    + 'install_renew_hook() { echo "install_renew_hook $VARIC_HOOK_DIR" >>"$STUB_LOG"; }\nhealth() { echo "health $1" >>"$STUB_LOG"; }\n'
)


class Release(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = os.path.realpath(tmp.name)
        self.root = os.path.join(self.dir, 'root')
        self.opt = os.path.join(self.root, 'opt', 'varic')
        self.env = os.path.join(self.root, 'etc', 'varic', 'varic.env')
        os.makedirs(os.path.dirname(self.env))
        self.old = self.release('0.3.0')
        self.new = self.release('0.3.1')
        os.symlink(self.old, os.path.join(self.opt, 'current'))
        self.bin = os.path.join(self.dir, 'bin')
        os.mkdir(self.bin)
        self.log = os.path.join(self.dir, 'calls.log')
        open(self.log, 'w').close()
        for name, body in {
            'docker': RELEASE_DOCKER,
            'curl': CURL,
            'df': DF,
            'id': '#!/bin/sh\necho 0\n',
            'git': '#!/bin/sh\nexit 128\n',
        }.items():
            path = os.path.join(self.bin, name)
            with open(path, 'w') as fh:
                fh.write(body)
            os.chmod(path, 0o755)

    def release(self, version):
        d = os.path.join(self.opt, 'releases', version)
        shutil.copytree(
            os.path.join(ROOT, 'infra', 'scripts', 'selfhost'),
            os.path.join(d, 'infra', 'scripts', 'selfhost'),
        )
        for f in ('renderer_smoke.sh',):
            shutil.copy(
                os.path.join(ROOT, 'infra', 'scripts', f), os.path.join(d, 'infra', 'scripts')
            )
        shutil.copy(os.path.join(ROOT, '.env.prod.example'), d)
        with open(os.path.join(d, 'VERSION'), 'w') as fh:
            fh.write(version + '\n')
        os.symlink(self.env, os.path.join(d, '.env.prod'))
        return d

    def run_in(self, cwd, script, **env):
        full = {
            'PATH': f'{self.bin}:/usr/bin:/bin',
            'HOME': self.dir,
            'COPYFILE_DISABLE': '1',
            'STUB_LOG': self.log,
            'FREE_KB': str(100 * 1024 * 1024),
            'VARIC_ROOT': self.root,
            'VARIC_HEALTH_TRIES': '1',
            **env,
        }
        return subprocess.run(
            ['bash', '-c', SOURCED + script],
            cwd=cwd,
            env=full,
            capture_output=True,
            text=True,
            timeout=60,
        )

    def lines(self):
        with open(self.log) as fh:
            return fh.read().splitlines()

    def link(self, name):
        return os.readlink(os.path.join(self.opt, name))

    def installed(self):
        with open(self.env, 'w') as fh:
            fh.write('VARIC_DOMAIN=varic.example.com\nPOSTGRES_USER=u\n')
