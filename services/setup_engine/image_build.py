"""Build the repository's own image, read what it carries, and keep one image per project.

`setup_core.repo_image` says what to build; this runs it on the box's engine. Every failure is
a sentence the thread shows before setup carries on the usual way -- never a BoxFault: the
person's project is not broken because its image would not build here.

- `build`: the engine's own build, from the repository root, ended at `BUILD_S` or on Stop. Its
  layer cache decides what is stale, so a rebuild of an unchanged Dockerfile is seconds.
- `probe`: one throwaway container, no network, no mount: where the code goes (the compose
  target, else the image's WORKDIR), the tools the cage needs, which dependency folders the
  image built under that path, glibc, and the declared runtimes' versions.
- `prune`: after a good build, the project's older images go; only the one in use stays.
"""

from __future__ import annotations

import os
import subprocess
import threading
import time
from collections import deque
from dataclasses import dataclass, field

from setup_core import cage_argv, compose_app, proc, repo_image
from setup_engine import container

BUILD_S = int(os.environ.get('VARIC_SETUP_IMAGE_BUILD_S') or 900)
PROBE_S = 60
TAIL = 12
#: What a project installs under its code path that the image may already have built.
DEP_DIRS = ('node_modules', '.venv', 'venv', 'vendor/bundle')
_NONE = "so Varic set up without the repository's own image"

PROBE_SH = r"""r="$1"; shift; miss=''
for c in sleep ls id; do command -v "$c" >/dev/null 2>&1 || miss="$miss $c"; done
command -v curl >/dev/null 2>&1 || command -v node >/dev/null 2>&1 \
  || command -v python3 >/dev/null 2>&1 || miss="$miss curl|node|python3"
echo "missing=$miss"
# Writable by this user from its mode bits: the probe's root is read-only, so `-w` says no to
# everything, and the cage has no CAP_DAC_OVERRIDE, so root is held to the bits too.
wr() { s=$(stat -c '%u %g %a' "$1" 2>/dev/null) || { [ -w "$1" ]; return; }; set -- $s
  m=${3#"${3%???}"}; u=$(id -u)
  [ "$1" = "$u" ] && [ $(( ${m%??} & 2 )) -ne 0 ] && return 0
  g=${m#?}; id -G | tr ' ' '\n' | grep -qx "$2" && [ $(( ${g%?} & 2 )) -ne 0 ] && return 0
  [ $(( ${m#??} & 2 )) -ne 0 ]; }
for d in node_modules .venv venv vendor/bundle; do [ -d "$r/$d" ] && wr "$r/$d" && echo "dep=$d"; done
for f in /lib/libc.so.6 /lib64/libc.so.6 /lib/*-linux-gnu/libc.so.6 /usr/lib/*-linux-gnu/libc.so.6 \
  /usr/lib64/libc.so.6; do [ -e "$f" ] && { echo "glibc=$(getconf GNU_LIBC_VERSION 2>/dev/null \
  | cut -d' ' -f2)"; break; }; done
{ command -v curl || command -v wget || command -v node || command -v python3; } >/dev/null 2>&1 \
  && echo fetch=1
while [ $# -ge 3 ]; do
  command -v "$2" >/dev/null 2>&1 && echo "lang=$1 $("$2" "$3" 2>&1 | head -n 1)"; shift 3
done
exit 0"""


@dataclass
class Carried:
    """What the built image has, as the cage and the runtime pre-step need it."""

    root: str
    deps: list = field(default_factory=list)
    glibc: bool = False
    fetch: bool = False
    provided: dict = field(default_factory=dict)  # lang -> its version line
    libc: str = ''  # glibc's version: what a store build links against


def _label(src) -> str:
    stage = f', stage `{src.target}`' if src.target else ''
    return f"Building the repository's own image (`{src.dockerfile}`{stage})"


def _run(argv: list, *, cwd: str, timeout_s: float, cancel) -> tuple:
    """`(exit code or None, tail, why it ended early or '')`, killed as a group at the end."""
    p = subprocess.Popen(  # noqa: S603 -- argv list, never a shell string
        argv, cwd=cwd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
        errors='replace', start_new_session=True,
    )  # fmt: skip
    ring: deque = deque(maxlen=200)
    reader = threading.Thread(target=lambda: ring.extend(p.stdout), daemon=True)
    reader.start()
    end, ended = time.monotonic() + timeout_s, ''
    while p.poll() is None:
        if cancel is not None and cancel.is_set():
            ended = 'stopped'
        elif time.monotonic() >= end:
            ended = 'timeout'
        if ended:
            proc.stop_group(p)
            break
        time.sleep(0.2)
    reader.join(timeout=5)
    p.stdout.close()
    return p.returncode, ''.join(list(ring)[-TAIL:]).strip(), ended


def _timeouts() -> str:
    """The box's record of builds that ran out of time, by tag (one per Dockerfile hash)."""
    state = os.environ.get('XDG_STATE_HOME') or os.path.join(
        os.path.expanduser('~'), '.local', 'state'
    )
    return os.path.join(state, 'varic', 'repo-image-timeouts')


def _timed_out(tag: str) -> bool:
    try:
        with open(_timeouts(), encoding='utf-8') as fh:
            return tag in fh.read().split()
    except OSError:
        return False


def build(rt_bin, root, src, tag, *, proxy='', network='', emit=None, cancel=None, timeout_s=0):
    """'' when built, else why not: a sentence ending on the build's own last lines. A build
    that ran out of time is not tried again until its Dockerfile changes (a new tag)."""
    if _timed_out(tag):
        return (
            f'Building `{src.dockerfile}` ran out of time before, so Varic does not try again until '
            f'`{src.dockerfile}` changes, {_NONE}.'
        )
    emit = emit or (lambda ev: None)
    label = _label(src)
    emit({'event': 'step_started', 'id': label})
    argv = repo_image.build_argv(rt_bin, src, tag, proxy=proxy, network=network)
    limit = timeout_s or BUILD_S
    try:
        code, tail, ended = _run(argv, cwd=root, timeout_s=limit, cancel=cancel)
    except OSError as exc:
        code, tail, ended = None, str(exc), ''
    ok = code == 0 and not ended
    emit({'event': 'step_finished', 'id': label, 'state': 'ok' if ok else 'failed'})
    if ok:
        return ''
    if ended == 'stopped':
        return f'Building `{src.dockerfile}` was stopped.'
    if ended == 'timeout':
        os.makedirs(os.path.dirname(_timeouts()), exist_ok=True)
        with open(_timeouts(), 'a', encoding='utf-8') as fh:
            fh.write(tag + '\n')
        return f'Building `{src.dockerfile}` took longer than {limit // 60} minutes, {_NONE}.'
    if 'no matching manifest' in tail.lower():
        return (
            f"`{src.dockerfile}` starts from an image with no build for this machine's CPU "
            f'architecture, {_NONE}.'
        )
    return f'Building `{src.dockerfile}` failed, {_NONE}. The build ended:\n{tail}'


def _where(mount: str, workdir: str) -> str:
    for path in (mount, workdir):
        if path.startswith('/') and not compose_app.reserved(path):
            return os.path.normpath(path)
    return container.WORKDIR


def probe(rt_bin, tag, *, mount='', langs=(), user='', workspace=''):
    """`Carried`, or the sentence saying what the image lacks. `langs`: `(lang, program, flag)`.
    With `workspace`, a last run starts it the way the cage will -- the project mounted at its
    root, `--read-only` -- so a root the cage cannot start in is said here, not a box fault."""
    try:
        wd = subprocess.run(
            [rt_bin, 'image', 'inspect', '--format', '{{.Config.WorkingDir}}', tag],
            capture_output=True, text=True, timeout=PROBE_S,
        )  # fmt: skip
        root = _where(mount, (wd.stdout or '').strip())
        argv = [rt_bin, 'run', '--rm', '--network', 'none',
                *cage_argv.hardening_args(pids=64, mem_mb=512, cpus='1', tmp_mb=64),
                *(['--user', user] if user else []), '--entrypoint', 'sh', tag,
                '-c', PROBE_SH, 'sh', root, *[x for t in langs for x in t]]  # fmt: skip
        done = subprocess.run(argv, capture_output=True, text=True, timeout=PROBE_S)
        trial = _trial(rt_bin, tag, root, user, workspace) if workspace else None
    except (OSError, subprocess.SubprocessError) as exc:
        return f'The image could not be started to look inside it ({exc}), {_NONE}.'
    out = done.stdout or ''
    if done.returncode != 0 or 'missing=' not in out:
        said = (done.stderr or out).strip()[:300]
        return f'The image could not be started to look inside it ({said}), {_NONE}.'
    if trial is not None and trial.returncode != 0:
        said = (trial.stderr or trial.stdout or '').strip()[:300]
        return f'The image would not start with the project at `{root}` ({said}), {_NONE}.'
    got = Carried(root)
    for line in out.splitlines():
        key, _, value = line.partition('=')
        if key == 'missing' and value.split():
            named = ', '.join(value.split()).replace('curl|node|python3', 'curl, node or python3')
            return f'The image has no {named}, which setup runs with, {_NONE}.'
        if key == 'dep':
            got.deps.append(value)
        elif key in ('glibc', 'fetch'):
            setattr(got, key, True)
            got.libc = value if key == 'glibc' else got.libc
        elif key == 'lang':
            lang, _, version = value.partition(' ')
            got.provided[lang] = version.strip()
    return got


def _trial(rt_bin, tag, root, user, workspace):
    argv = [rt_bin, 'run', '--rm', '--network', 'none',
            *cage_argv.hardening_args(pids=64, mem_mb=512, cpus='1', tmp_mb=64),
            *(['--user', user] if user else []), '--workdir', root,
            '--volume', f'{workspace}:{root}:ro', '--entrypoint', 'sh', tag, '-c', 'sleep 0 && ls -A .']  # fmt: skip
    return subprocess.run(argv, capture_output=True, text=True, timeout=PROBE_S)


def prune(rt_bin, pid, keep: str) -> None:
    """The project's images older than `keep`, the one just built: a newer one is another
    run's. One a container holds stays (the engine refuses, and that is not an error)."""
    try:
        done = subprocess.run(
            [rt_bin, 'images', '--filter', f'before={keep}',
             '--filter', f'label={repo_image.PROJECT_LABEL}={pid}',
             '--filter', f'label={repo_image.LABEL}=1', '--format', '{{.Repository}}:{{.Tag}}'],
            capture_output=True, text=True, timeout=PROBE_S,
        )  # fmt: skip
        for ref in (done.stdout or '').split():
            name = ref.removeprefix('localhost/')
            if name != keep and not ref.endswith(':<none>'):
                subprocess.run([rt_bin, 'rmi', ref], capture_output=True, timeout=PROBE_S)
    except (OSError, subprocess.SubprocessError):
        pass
