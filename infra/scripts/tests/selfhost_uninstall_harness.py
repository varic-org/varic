"""The machine `sudo varic uninstall` runs on, for test_selfhost_uninstall*.py: the installed CLI
in a release under a scratch VARIC_ROOT, and stand-ins for docker, systemctl, certbot, iptables,
id and flock that record their calls. docker keeps its containers, volumes, networks and images
in files, each with its compose project, and honours `--filter label=…`, so a sweep really
empties them and only them. The stand-in `rm` refuses any path outside the scratch root, so a
mistake here cannot remove anything real. Not a test module.
"""

import os
import pty
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

from selfhost_harness import ROOT

PG_DIGEST = 'sha256:' + 'a' * 64
RECORD = '#!/bin/bash\nprintf \'%s %s\\n\' "$(basename "$0")" "$*" >>"$STUB_LOG"\n'
SYSTEMCTL = RECORD + '[ "$1" != daemon-reload ] || [ -z "${RELOAD_FAIL:-}" ] || exit 1\n'
RM = (
    RECORD + 'for a in "$@"; do\n'
    '  case "$a" in -*) ;; "$STUB_ROOT"/*) ;; *) echo "REFUSED rm $a" >>"$STUB_LOG"; exit 9 ;; esac\n'
    'done\nexec /bin/rm "$@"\n'
)
# $STUB_STATE: containers "<id> <working_dir> <project>", volumes and networks "<name> <project>",
# images "<repo> <tag> <digest>". DOCKER_DOWN: every call fails, as with the daemon stopped.
DOCKER = r"""#!/bin/bash
printf 'docker %s\n' "$*" >>"$STUB_LOG"
[ -z "${DOCKER_DOWN:-}" ] || { echo 'Cannot connect to the Docker daemon' >&2; exit 1; }
S="$STUB_STATE"
proj='' prev=''
for a in "$@"; do
  [ "$prev" != --filter ] || case "$a" in label=com.docker.compose.project=*) proj="${a#*project=}" ;; esac
  prev="$a"
done
list() { awk -v p="$proj" 'p == "" || $NF == p {print $1}' "$S/$1"; }
keep() { awk "${@:2}" "$1" "$S/$F" >"$S/$F.n"; mv "$S/$F.n" "$S/$F"; }
img() {  # ref → awk condition on "repo tag digest"
  case "$1" in *@*) echo "\$1 == \"${1%@*}\" && \$3 == \"${1#*@}\"" ;; *) echo "\$1 == \"${1%:*}\" && \$2 == \"${1##*:}\"" ;; esac
}
case "$1" in
  info) ;;
  compose)
    case "$*" in
      *pg_isready*|*" up -d db redis"*) ;;
      *pg_database_size*) echo 1048576 ;;
      *"--entrypoint du"*) printf '1\t/app/chat_attachments\n1024\ttotal\n' ;;
      *pg_dump*) [ -z "${BACKUP_FAIL:-}" ] || exit 1; echo '-- dump' ;;
      *"--entrypoint tar"*) printf 'volume-bytes' ;;
      *" down "*) [ -z "${DOWN_FAIL:-}" ] || exit 1; F=containers; keep '$NF != "varic"' ;;
    esac ;;
  ps) list containers ;;
  inspect) awk -v i="${@: -1}" '$1 == i {print $2}' "$S/containers" ;;
  rm) [ -z "${RM_FAIL:-}" ] || exit 1; F=containers; for a in "${@:2}"; do [ "$a" = -f ] || keep '$1 != i' -v i="$a"; done ;;
  network) F=networks; case "$2" in ls) list networks ;; rm) for a in "${@:3}"; do keep '$1 != i' -v i="$a"; done ;; esac ;;
  volume)
    F=volumes
    case "$2" in
      ls) list volumes ;;
      inspect) awk -v i="$3" '$1 == i {f=1} END {exit !f}' "$S/volumes" ;;
      rm) [ -z "${VOLUME_RM_FAIL:-}" ] || exit 1; for a in "${@:3}"; do keep '$1 != i' -v i="$a"; done ;;
    esac ;;
  image)
    F=images
    case "$2" in
      ls) cat "$S/images" ;;
      inspect) awk "$(img "$3") {f=1} END {exit !f}" "$S/images" ;;
      rm)
        case " ${IMAGE_BUSY:-} " in *" ${3%%[:@]*} "*) echo "conflict: image is being used" >&2; exit 1 ;; esac
        awk "$(img "$3") {f=1} END {exit !f}" "$S/images" || { echo "No such image: $3" >&2; exit 1; }
        keep "!($(img "$3"))" ;;
    esac ;;
esac
"""
WORKER = '#!/bin/bash\nprintf \'varic-box %s\\n\' "$*" >>"$STUB_LOG"\n[ -z "${WORKER_FAIL:-}" ] || exit 1\n/bin/rm -rf "$STUB_ROOT/etc/varic-host"\n'

PROGRAM = (
    'etc/systemd/system/varic-backup.service',
    'etc/systemd/system/varic-backup.timer',
    'etc/letsencrypt/renewal-hooks/deploy/varic-nginx-reload',
    'usr/local/sbin/varic-box-isolation',
    'etc/systemd/system/varic-box-isolation.service',
    'opt/varic',
    'usr/local/bin/varic',
)
DATA = ('etc/varic', 'var/lib/varic')
DATA_FILES = ('var/lib/varic/sites/x', 'var/lib/varic/backups/old.tar.gz')
NOT_OURS = (
    'etc/letsencrypt/live/other.example/fullchain.pem',
    'etc/letsencrypt/live/varic.example.com/fullchain.pem',
    'etc/other/x.conf',
    'var/lib/docker/x',
    'var/lib/varic-data/x',
    'swapfile',
    'usr/local/bin/cosign',
    'var/www/certbot/x',
    'opt/maestro/x',
)
FOREIGN_CONTAINER = 'f1 /srv/other other'
VOLUMES = 'varic_postgres_data varic\nvaric_static_volume varic\nvaric_chat_attachments varic\nother_data other\n'
NETWORKS = 'varic_core varic\nother_net other\n'
IMAGES = (
    'ghcr.io/varic-org/varic-backend <none> sha256:b\n'
    'ghcr.io/varic-org/varic-web <none> sha256:w\n'
    'varic.local/varic-renderer 0.3.1-abc <none>\n'
    'ghcr.io/varic-org/varic-backendx 1 <none>\n'
    'ghcr.io/other/app 1 <none>\n'
    'postgres 16 <none>\n'
    f'postgres <none> {PG_DIGEST}\n'
    'redis 7-alpine <none>\n'
)
ENV = 'VARIC_DOMAIN=varic.example.com\nVARIC_DATA_DIR={data}\nPOSTGRES_USER=u\n'


class Case(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(os.path.realpath(tmp.name))
        self.root = self.tmp / 'root'
        self.opt = self.root / 'opt/varic'
        self.build(self.opt)

    def build(self, opt):
        """The installed server, its release under `opt` (which may sit behind a link)."""
        self.rel = opt / 'releases/0.3.1'
        for d in ('scripts/selfhost', 'selfhost'):
            shutil.copytree(Path(ROOT, 'infra', d), self.rel / 'infra' / d)
        (self.rel / 'VERSION').write_text('0.3.1\n')
        (self.rel / 'docker-compose.prod.yml').write_text(
            f'name: varic\nservices:\n  db:\n    image: postgres@{PG_DIGEST}\n'
        )
        (self.root / 'etc/varic').mkdir(parents=True)
        (self.rel / '.env.prod').symlink_to(self.root / 'etc/varic/varic.env')
        self.write_env()
        (opt / 'current').symlink_to(self.rel)
        (opt / '.installed').write_text('')
        for rel in PROGRAM[:5] + NOT_OURS + DATA_FILES:
            (self.root / rel).parent.mkdir(parents=True, exist_ok=True)
            (self.root / rel).write_text('x')
        (self.root / 'usr/local/bin/varic').symlink_to(self.opt / 'current/infra/selfhost/varic')
        renewal = self.root / 'etc/letsencrypt/renewal'
        renewal.mkdir(parents=True)
        (renewal / 'varic.example.com.conf').write_text('x')
        self.state = self.tmp / 'state'
        self.state.mkdir()
        self.docker_state(self.rel)
        self.bin = self.tmp / 'bin'
        self.bin.mkdir()
        for name, body in {
            'docker': DOCKER,
            'rm': RM,
            'systemctl': SYSTEMCTL,
            'certbot': RECORD,
            'iptables': RECORD,
            'flock': RECORD,
            'git': '#!/bin/sh\nexit 128\n',
            'id': '#!/bin/sh\necho "${STUB_UID:-0}"\n',
            'df': '#!/bin/sh\nprintf "F 1 1 U C M\\n/dev/x 1 1 %s 1%% /\\n" 104857600\n',
        }.items():
            self.stub(self.bin / name, body)
        self.log = self.tmp / 'calls.log'
        self.log.write_text('')

    def stub(self, path, body):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(body)
        path.chmod(0o755)

    def write_env(self, extra='', data=None):
        env = ENV.format(data=data or self.root / 'var/lib/varic') + extra
        (self.root / 'etc/varic/varic.env').write_text(env)

    def docker_state(self, workdir, **over):
        state = {
            'containers': f'c1 {workdir} varic\nc2 {workdir} varic\n{FOREIGN_CONTAINER}\n',
            'volumes': VOLUMES,
            'networks': NETWORKS,
            'images': IMAGES,
            **over,
        }
        for name, text in state.items():
            (self.state / name).write_text(text)

    def env(self, **extra):
        return {
            'PATH': f'{self.bin}:/usr/bin:/bin',
            'HOME': str(self.tmp),
            'VARIC_ROOT': str(self.root),
            'STUB_ROOT': str(self.root),
            'STUB_LOG': str(self.log),
            'STUB_STATE': str(self.state),
            'VARIC_DB_WAIT': '1',
            **extra,
        }

    def varic(self, *args, cli=None, **env):
        return subprocess.run(
            ['bash', str(cli or self.root / 'usr/local/bin/varic'), 'uninstall', *args],
            env=self.env(**env),
            stdin=subprocess.DEVNULL,
            capture_output=True,
            text=True,
            timeout=60,
        )

    def typed(self, answer, *args):
        master, slave = pty.openpty()
        os.write(master, answer.encode() + b'\n')
        p = subprocess.run(
            ['bash', str(self.root / 'usr/local/bin/varic'), 'uninstall', *args],
            env=self.env(),
            stdin=slave,
            capture_output=True,
            text=True,
            timeout=60,
        )
        os.close(slave)
        os.close(master)
        return p

    def calls(self):
        return self.log.read_text().splitlines()

    def left(self, rels):
        return [r for r in rels if (self.root / r).exists() or (self.root / r).is_symlink()]

    def state_of(self, name):
        return (self.state / name).read_text().splitlines()

    def backups(self):
        return sorted(self.root.glob('root/varic-final-*.tar.gz'))

    def first_removal(self):
        gone = {f'{self.root}/{p}' for p in PROGRAM + DATA}
        return next(
            i
            for i, c in enumerate(self.calls())
            if (c.startswith('docker compose') and ' down ' in c)
            or c.startswith(('varic-box ', 'docker rm ', 'docker volume rm ', 'docker network rm '))
            or (c.startswith('rm ') and c.split()[-1] in gone)
        )

    def foreign_survived(self):
        self.assertIn(FOREIGN_CONTAINER, self.state_of('containers'))
        self.assertIn('other_data other', self.state_of('volumes'))
        self.assertIn('other_net other', self.state_of('networks'))
        self.assertIn('ghcr.io/other/app 1 <none>', self.state_of('images'))
        self.assertEqual(self.left(NOT_OURS), list(NOT_OURS))
        self.assertFalse([c for c in self.calls() if c.startswith('REFUSED')], self.calls())

    def untouched(self):
        self.assertEqual(self.left(PROGRAM + DATA), list(PROGRAM + DATA))
        self.assertEqual(self.state_of('volumes'), VOLUMES.splitlines())
        self.assertEqual(self.state_of('networks'), NETWORKS.splitlines())
        self.assertEqual(self.state_of('images'), IMAGES.splitlines())
        self.assertEqual(len(self.state_of('containers')), 3)
