"""WHICH container runtime, and the one argv both of them get.

`setup_core/cage_argv.py` already emits the hardening as fragments; this is the value
object above it plus the single `run_argv` every caller uses, so "the cage" is one list
built in one place rather than a shape each caller assembles from the same parts.

**Docker and podman are BOTH first class.** Measured on an Ubuntu 22.04 worker box 2026-09-24, plain
docker with no podman and no gVisor: a `node:18` container built a project on a `node:20`
host and left the host's node, python and apt untouched. That is the whole product promise
-- environment hygiene, not containment of hostile code -- so requiring podman or gVisor
would block the only box a self-hoster actually has for a guarantee we are not making.
gVisor, an `--internal` network and the allowlist proxy stay available as knobs (the production server
runs all three, measured working) and are NEVER required.

**Three measured facts are compiled into the argv here, and each one was a real failure:**

1. **`--user <uid>:<gid>`.** Rootful docker writes into a bind mount as ROOT. The non-root
   agent then cannot delete the worktree and the next run cannot write into it -- a
   permissions bug that surfaces days after the architecture looked fine. Rootless podman
   does not need it (the userns already maps the host user), so it is a value the caller
   passes rather than something inferred from the binary.
2. **`npm_config_cache` on a tmpfs.** The default is `$HOME/.npm`; with `--read-only` the
   install fails in a way that reads like a broken sandbox.
3. **Per-container `--memory` / `--cpus` / `--pids-limit` are DECORATIVE under rootless
   podman with the cgroupfs manager** -- a 256m-capped container allocated 800MB and
   `/sys/fs/cgroup/memory.max` was absent. They stay in the argv because they DO hold under
   rootful docker, but nothing here, in a doc or in a UI string may present them as what
   protects the box. The kernel-enforced backstop is the systemd unit's `MemoryMax=` /
   `CPUQuota=` / `TasksMax=`, and `install_host_agent.sh` writes it.
"""

from __future__ import annotations

import os
import subprocess
from dataclasses import dataclass

from setup_core import cage_argv

#: Where the repository is mounted inside the container. The agent is told this path and
#: every containment check is made against it.
WORKDIR = '/work/app'
#: A writable HOME on a read-only root: npm, pip and corepack all write under it. EXEC, unlike
#: docker's tmpfs default: corepack downloads pnpm there and runs it (pnpm 10+ is a native
#: binary, EACCES on noexec), and the workspace it installs into is executable anyway.
HOME_DIR = '/tmp/home'
#: corepack's pnpm/yarn shims (`exec_path`), first on every command's PATH.
BIN_DIR = f'{HOME_DIR}/bin'


def scratch(root: str) -> tuple:
    """`(TMPDIR, cache dir)` for a project at `root` in the container. Every command's
    TMPDIR/GOTMPDIR is on the project's own disk under Varic's throwaway folder
    (`.varic-scratch`, which the untracked-file guard ignores): `/tmp` is noexec, so pip's build
    isolation (a compiled `.so`) and `go run` fail there, and HOME's tmpfs is 1 GB, which a big
    Python install fills (2026-12-10). pip's and uv's download caches sit beside it for the same
    reason. A Varic setting, never saved env."""
    return f'{root}/.varic-scratch/tmp', f'{root}/.varic-scratch/cache'


def py_user(root: str) -> str:
    """`pip install` with no venv goes to the user site, which is under HOME: the 1 GB tmpfs.
    ttyu's requirements filled it at 727 MB and the run failed `disk_full` (2026-12-16), so the
    user site is on the project's disk beside TMPDIR, and its `bin` is on PATH."""
    return f'{root}/.varic-scratch/py'


EXEC_TMP, DISK_CACHE = scratch(WORKDIR)
#: npm's cache, explicitly OFF the read-only root and on the /tmp tmpfs, so it is writable
#: during the run and gone the moment the container stops.
NPM_CACHE = '/tmp/npmcache'
#: Wall clock for the whole container, independent of any one command's timeout: only the
#: backstop for a box agent that died without closing it (`--rm` and the startup sweep are
#: the cleanup). It must outlast a whole conversation -- messages of up to an hour each
#: (`budget.RUN_BUDGET_S`), a pause after 30 idle minutes. At 1800 s ttyu's container (and
#: every service in it) was gone at minute 30 and the end check died as a box fault
#: (2026-12-16).
CONTAINER_WALL_S = 6 * 3600
#: What the container may spend when the box's memory is unknown. A measured box gives the
#: setup container all of its memory but `RESERVE_MB` (`memory_limit`). See the docstring:
#: enforced under rootful docker, ignored under rootless podman + cgroupfs, and never the
#: thing that protects the box.
MEMORY_MB = 4096
#: What a box keeps for itself (OS, the box agent): this, or 15% of its memory if larger.
RESERVE_MB = 1024
CPUS = '2'
PIDS = 512
TMP_MB = 1024
#: Room for `varic-service`'s database (postgres ~150 MB installed, mysql ~450 MB with its
#: data) beside the package managers' own state. A cap, not a reservation.
HOME_MB = 1024

#: What a project is run inside when it does not say. A repository that declares its own
#: image should be given that instead; this is the floor, not a recommendation.
DEFAULT_IMAGE = 'node:22'

#: Preference order. podman first because a rootless userns is a better default posture and
#: it needs no `--user`; docker second because it is what a box already has.
SUPPORTED = ('podman', 'docker')


@dataclass(frozen=True)
class Runtime:
    """What this box can actually do, MEASURED at startup and never read from config.

    `cgroup_enforced` in particular is a measurement and not an inference from `bin`:
    rootful docker enforces the limits and rootless podman with the cgroupfs manager
    silently does not, and only running a container tells you which you have.
    """

    bin: str
    version: str = ''
    rootless: bool = False
    oci_runtime: str = ''
    cgroup_enforced: bool = False
    #: The engine's memory in MB (`engine_memory_mb`), 0 when unread.
    mem_total_mb: int = 0

    @property
    def name(self) -> str:
        return os.path.basename(self.bin)


def detect(*, run=subprocess.run, candidates=SUPPORTED, oci_runtime: str = '') -> Runtime | None:
    """The first runtime on this box that answers `--version`, or None.

    None rather than a default: a box that cannot start a container must refuse work and
    say so, and a Runtime that names a binary nobody has turns that into a stack trace on
    the first claim instead of a sentence in the console.
    """
    for name in candidates:
        try:
            done = run([name, '--version'], capture_output=True, text=True, timeout=30)
        except (OSError, subprocess.SubprocessError):
            continue
        if done.returncode != 0:
            continue
        return Runtime(
            bin=name,
            version=(done.stdout or done.stderr or '').strip(),
            rootless=(name == 'podman'),
            oci_runtime=oci_runtime,
            mem_total_mb=engine_memory_mb(name, run=run),
        )
    return None


def engine_memory_mb(name: str, *, run=subprocess.run) -> int:
    """The memory the container engine can hand out, in MB, or 0. Asked of the engine, not
    the host: on a Mac podman's VM is smaller than the Mac."""
    fmt = '{{.Host.MemTotal}}' if os.path.basename(name) == 'podman' else '{{.MemTotal}}'
    try:
        done = run([name, 'info', '--format', fmt], capture_output=True, text=True, timeout=30)
        return int(str(done.stdout).strip()) // (1024 * 1024) if done.returncode == 0 else 0
    except (OSError, subprocess.SubprocessError, ValueError, TypeError):
        return 0


def memory_limit(total_mb: int) -> int:
    """The setup container's memory: the box's, less what the box keeps for itself. A fixed
    4 GB killed a Django + Celery + Next.js project on a box with room to spare (2026-12-12)."""
    if total_mb <= 0:
        return MEMORY_MB
    return max(512, total_mb - max(RESERVE_MB, total_mb * 15 // 100))


# -- where a unit of work lives on the box ----------------------------------------------


def mirror_path(root: str, *, project_id) -> str:
    """The per-project bare mirror. Shared by every worktree of that repo, deliberately:
    it is the difference between a 20-second and a two-minute clone once N worktrees of one
    repo are normal, and git objects are content-addressed. A shared PACKAGE cache is a
    different question and stays out -- a version-skewed one would undermine the
    multi-version coexistence this whole thing promises."""
    return os.path.join(root, str(project_id), 'mirror.git')


def workspace_path(root: str, *, project_id, work_id) -> str:
    """THE UNIT OF WORK is the worktree, so the path is keyed by `work_id`, never by
    `project_id` alone. Keyed by project, a second concurrent unit of the same repo
    overwrites the first and every path in the engine has to be rewritten to unpick it.
    It costs nothing today and `tests/test_container.py` asserts it before it can be got
    wrong."""
    return os.path.join(root, str(project_id), 'wt', str(work_id))


def container_name(kind: str, *, project_id, work_id) -> str:
    """Same rule, same reason: `<runtime> rm --force <name>` keyed by project would kill
    the first unit when the second one finished."""
    return f'varic-{kind}-{project_id}-{work_id}'


# -- the argv ----------------------------------------------------------------------------


def run_argv(
    rt: Runtime,
    *,
    image: str,
    name: str,
    workspace: str,
    env_names=(),
    publish=(),
    user: str = '',
    network: str = '',
    proxy: str = '',
    oci_runtime: str = '',
    wall_s: int = CONTAINER_WALL_S,
    mounts=(),
    extra_env=(),
    layout=(),
    root: str = WORKDIR,
    volumes=(),
) -> list:
    """The argv that starts one unit's container. Pure, so a test reads it with no daemon.

    `env_names` are passed as bare `--env NAME`, never `--env NAME=value`: both runtimes
    read a bare name from the environment of the process that spawned them, so a project's
    secrets never appear on the host's command line, where `ps aux` shows them to every
    user on the box and the runtime logs them. `extra_env` is Varic's own `(K, V)` settings
    (the runtimes' JAVA_HOME and the like), never a secret, so it goes as `K=V`.

    `mounts` are `(host, inner, 'ro')`: the runtime store, read-only. The workspace is the
    one writable mount the cage ever gets; anything else asked rw is refused here. `layout`
    is `(folder, target)` from `compose_app.mountable`: a folder OF the workspace mounted a
    second time where the project's own compose file puts it. `root`: where the workspace is
    mounted and commands run (the repository's own image puts it at its code path); `volumes`:
    anonymous volumes, the image's own dependency folders under it (`/app/node_modules`).
    """
    if any(mode != 'ro' for _, _, mode in mounts):
        raise ValueError('a cage mount other than the workspace is read-only')
    tmp, cache = scratch(root)
    argv = [
        rt.bin,
        'run',
        '--detach',
        '--name',
        name,
        # A setup container is disposable by definition, and leaving them behind is how a
        # box fills up. The startup sweep in `host_agent` is the backstop for a box killed
        # mid-run, which never reaches any `finally`.
        '--rm',
        *cage_argv.hardening_args(
            pids=PIDS, mem_mb=memory_limit(rt.mem_total_mb), cpus=CPUS, tmp_mb=TMP_MB
        ),
        '--tmpfs',
        f'{HOME_DIR}:rw,exec,size={HOME_MB}m,mode=1777',
        '--env',
        f'HOME={HOME_DIR}',
        '--env',
        f'TMPDIR={tmp}',
        '--env',
        f'GOTMPDIR={tmp}',
        '--env',
        f'PIP_CACHE_DIR={cache}/pip',
        '--env',
        f'PYTHONUSERBASE={py_user(root)}',
        '--env',
        f'UV_CACHE_DIR={cache}/uv',
        '--env',
        'COREPACK_ENABLE_DOWNLOAD_PROMPT=0',
        # MEASURED, not defensive: the default is `$HOME/.npm` and a read-only root turns
        # that into an install failure that reads like a broken sandbox.
        '--env',
        f'npm_config_cache={NPM_CACHE}',
        '--env',
        f'YARN_CACHE_FOLDER={NPM_CACHE}',
        *cage_argv.oci_runtime_args(oci_runtime or rt.oci_runtime),
        '--workdir',
        root,
        '--volume',
        f'{workspace}:{root}:rw',
    ]
    for folder, target in layout:
        inside = os.path.normpath(os.path.join(workspace, folder))
        if inside == workspace or inside.startswith(workspace.rstrip('/') + '/'):
            argv += ['--volume', f'{inside}:{target}:rw']
    for path in volumes:
        argv += ['--volume', path]
    for host, inner, _ in mounts:
        argv += ['--volume', f'{host}:{inner}:ro']
    for key, value in extra_env:
        argv += ['--env', f'{key}={value}']
    if user:
        # Rootful docker writes root-owned files into the bind mount without this, and the
        # agent that has to clean the worktree up is not root. Empty means "do not guess" --
        # a rootless podman userns already maps the host user.
        argv += ['--user', user]
    for token in cage_argv.egress_args(network):
        # `--dns=none` is podman's; docker has no equivalent and rejects it outright, so the
        # network wall (a user-defined `--internal` bridge) still applies there and only the
        # DNS switch is dropped. This is the ONE divergence between the two runtimes, and it
        # is on an optional knob rather than on the hardening.
        if token == '--dns=none' and rt.bin != 'podman':
            continue
        argv.append(token)
    if network:
        for key, value in sorted(cage_argv.proxy_env(proxy).items()):
            argv += ['--env', f'{key}={value}']
    for host_port, container_port in publish:
        # Loopback only: a setup container serves the box it runs on, never the world.
        argv += ['--publish', f'127.0.0.1:{host_port}:{container_port}']
    for key in sorted(env_names):
        argv += ['--env', key]
    # Something that does not exit, so `exec` has a container to enter. Every command the
    # agent runs is an exec; the image's own entrypoint (a server, a migration) is not ours.
    argv += ['--entrypoint', 'sleep', image, str(wall_s)]
    return argv


#: The end check's `http_ok`, asked from INSIDE the container the commands ran in -- the cage
#: equivalent of the desktop asking its own localhost, and what `docs/SETUP_CAGE.md` promises:
#: no host port is published, so the host cannot reach the app and must not be the one asking
#: (real box, 2026-09-27: curl inside 200, the host's urllib refused, and the project was
#: blamed). curl, else node, else python3: whichever the image has. Prints the status on the
#: first line (000 when nothing answered), then at most 64 KiB of body. Redirects are NOT
#: followed, like the host check: a 302 to a login page is not the app working.
PROBE_SH = r"""
u="$1"; t="$2"; b=/tmp/.varic-probe
if command -v curl >/dev/null 2>&1; then
  c=$(curl -s --noproxy '*' -o "$b" -w '%{http_code}' --max-time "$t" "$u")
elif command -v node >/dev/null 2>&1; then c=$(node -e "$3" "$u" "$t" "$b")
elif command -v python3 >/dev/null 2>&1; then c=$(python3 -c "$4" "$u" "$t" "$b")
else echo 'none of curl, node or python3 is in this image'; exit 97
fi
echo "${c:-000}"; head -c 65536 "$b" 2>/dev/null; rm -f "$b"
"""
PROBE_NODE = (
    "const [u,t,b]=process.argv.slice(1);const fs=require('fs');"
    "fetch(u,{redirect:'manual',signal:AbortSignal.timeout(t*1000)})"
    '.then(async r=>{fs.writeFileSync(b,Buffer.from(await r.arrayBuffer()));console.log(r.status)})'
    ".catch(()=>console.log('000'))"
)
PROBE_PY = """
import sys, urllib.request as r, urllib.error as e
class N(r.HTTPRedirectHandler):
    def redirect_request(self, *a): return None
u, t, b = sys.argv[1:4]
try:
    x = r.build_opener(N).open(u, timeout=float(t)); c, d = x.status, x.read(65536)
except e.HTTPError as h:
    c, d = h.code, h.read(65536)
except Exception:
    c, d = '000', b''
open(b, 'wb').write(d); print(c)
"""


def probe_argv(rt_bin: str, name: str, url: str, timeout_s: float) -> list:
    return [
        rt_bin, 'exec', name, 'sh', '-c', PROBE_SH, 'sh',
        url, str(int(max(1, timeout_s))), PROBE_NODE, PROBE_PY,
    ]  # fmt: skip


#: pnpm and yarn without an image of our own: node images carry corepack but no shims, and
#: plain `corepack enable` writes to the read-only /usr/local/bin. Prints the image's PATH,
#: which BIN_DIR then leads. A non-node image just prints its PATH. `varic-service` (a
#: database under HOME, `varic_service.sh`) is written beside the shims.
PATH_SH = (
    'mkdir -p "$1" "$3" && printf %s "$2" > "$1/varic-service" && chmod +x "$1/varic-service"; '
    'command -v corepack >/dev/null 2>&1 '
    '&& corepack enable --install-directory "$1" >/dev/null 2>&1; printf %s "$PATH"'
)
SERVICE_SH = os.path.join(os.path.dirname(__file__), 'varic_service.sh')


def exec_path(rt_bin: str, name: str, prefix=(), root: str = WORKDIR) -> str:
    """The PATH every command in this started container runs with, '' to leave the image's.
    `prefix`: the store runtimes' bin dirs, ahead of the image's own -- and PATH_SH runs with
    them first, so `corepack enable` writes pnpm/yarn shims for the store's Node."""
    with open(SERVICE_SH, encoding='utf-8') as fh:
        helper = fh.read()
    lead = ':'.join((*prefix, f'{py_user(root)}/bin'))
    script = f'PATH="{lead}:$PATH"; {PATH_SH}' if lead else PATH_SH
    got = subprocess.run(
        [rt_bin, 'exec', name, 'sh', '-c', script, 'sh', BIN_DIR, helper, scratch(root)[0]],
        capture_output=True,
        text=True,
        timeout=60,
    )
    image_path = (got.stdout or '').strip()
    return f'{BIN_DIR}:{image_path}' if image_path else ''


#: Every process of one foreground command carries this in its env (children inherit it), so
#: Stop can end exactly that command in the container: killing the host's `exec` client leaves
#: the process running inside. The kill is its own exec, which does not carry the mark.
FG_MARK = 'VARIC_FG'
#: Prints how many marked processes are still there after the kill: 0 is the proof.
KILL_SH = r"""marked() { for d in /proc/[0-9]*; do
  [ "$(cut -d' ' -f3 "$d/stat" 2>/dev/null)" = Z ] && continue
  tr '\0' '\n' < "$d/environ" 2>/dev/null | grep -qx "VARIC_FG=$1" && echo "${d#/proc/}"
done; }
for i in 1 2 3 4 5; do
  left=$(marked "$1"); [ -z "$left" ] && break
  kill -9 $left 2>/dev/null; sleep 0.2
done
marked "$1" | wc -l; exit 0"""


def kill_argv(rt_bin: str, name: str, mark: str) -> list:
    return [rt_bin, 'exec', name, 'sh', '-c', KILL_SH, 'sh', mark]
