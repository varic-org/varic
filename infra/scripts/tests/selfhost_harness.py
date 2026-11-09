"""The stubbed host the selfhost helpers (infra/scripts/selfhost/*.sh) run under, for test_selfhost_scripts.py and
test_selfhost_trial.py: every external command (docker, getent, curl, df, git, id) a stub on
PATH in a temp dir, HOME inside it, the scripts run from a copy of themselves. Not a test module.
"""

import os
import shutil
import subprocess
import tempfile
import textwrap

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
SOURCED = 'set -euo pipefail; REPO_DIR="$PWD"; for f in lib env preflight tls backup trial; do . infra/scripts/selfhost/$f.sh; done\n'

DOCKER = r"""#!/bin/bash
printf '%s\n' "$*" >>"$STUB_LOG"
for a in "$@"; do
  case "$a" in *.yml) [ "$(basename "$a")" = docker-compose.prod.yml ] || cat "$a" >>"$STUB_LOG" ;; esac
done
case "$*" in
  *pg_isready*) exit "${PG_READY_RC:-0}" ;;
  *ON_ERROR_STOP*) cat >"$STUB_LOG.psql" ;;
  *"-C /app -xzf -"*) cat >"$STUB_LOG.volumes" ;;
  *"manage.py migrate"*) exit "${MIGRATE_RC:-0}" ;;
  *pg_database_size*) echo "${DB_BYTES:-1048576}" ;;
  *"--entrypoint du"*) printf '1\t/app/joblogs\n%s\ttotal\n' "${VOL_KB:-1024}" ;;
  *pg_dump*) echo '-- dump' ;;
  *"--entrypoint tar"*) printf 'volume-bytes' ;;
  *"nginx -t"*) printf '%b' "${NGINX_OUT:-}" >&2 ;;
esac
"""

# The first CURL_FAIL status probes answer 502, every later one a healthy 200 / 401: a new
# version that never comes up, then an old one that does.
CURL = r"""#!/bin/bash
case "$*" in
  *http_code*)
    n=$(( $(cat "$STUB_LOG.curl" 2>/dev/null || echo 0) + 1 )); echo "$n" >"$STUB_LOG.curl"
    if [ "$n" -le "${CURL_FAIL:-0}" ]; then echo 502; else case "$*" in */api/*) echo 401 ;; *) echo 200 ;; esac; fi ;;
  *) echo 203.0.113.7 ;;
esac
"""

DF = r"""#!/bin/bash
printf 'Filesystem 1024-blocks Used Available Capacity Mounted\n/dev/x 1 1 %s 1%% /\n' "$FREE_KB"
"""


class Harness:
    """Mixed into a TestCase."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = tmp.name
        self.repo = os.path.join(self.dir, 'repo')
        shutil.copytree(
            os.path.join(ROOT, 'infra', 'scripts', 'selfhost'),
            os.path.join(self.repo, 'infra', 'scripts', 'selfhost'),
        )
        shutil.copy(os.path.join(ROOT, '.env.prod.example'), self.repo)
        for f in ('renderer_smoke.sh',):
            shutil.copy(
                os.path.join(ROOT, 'infra', 'scripts', f),
                os.path.join(self.repo, 'infra', 'scripts'),
            )
        with open(os.path.join(self.repo, '.env.prod'), 'w') as fh:
            fh.write('VARIC_DOMAIN=varic.example.com\n')
        self.bin = os.path.join(self.dir, 'bin')
        os.mkdir(self.bin)
        self.log = os.path.join(self.dir, 'calls.log')
        open(self.log, 'w').close()
        self.stub('docker', DOCKER)
        self.stub('df', DF)
        self.stub(
            'git',
            '#!/bin/bash\nprintf "git %s\\n" "$*" >>"$STUB_LOG"\ncase "$*" in status*) printf "%b" "${GIT_STATUS:-}" ;; *HEAD) echo 0123456789abcdef ;;'
            ' *) echo "${@: -1}" ;; esac\n',
        )
        self.stub('id', '#!/bin/bash\necho 0\n')
        self.stub('curl', CURL)
        self.stub('getent', '#!/bin/bash\nexit 2\n')

    def stub(self, name, body):
        path = os.path.join(self.bin, name)
        with open(path, 'w') as fh:
            fh.write(body)
        os.chmod(path, 0o755)

    def run_sh(self, script, **env):
        full = {
            'PATH': f'{self.bin}:/usr/bin:/bin',
            'HOME': self.dir,
            'COPYFILE_DISABLE': '1',
            'STUB_LOG': self.log,
            'FREE_KB': str(100 * 1024 * 1024),
            **env,
        }
        return subprocess.run(
            ['bash', '-c', SOURCED + textwrap.dedent(script)],
            cwd=self.repo,
            env=full,
            capture_output=True,
            text=True,
            timeout=60,
        )

    def calls(self):
        with open(self.log) as fh:
            return fh.read()
