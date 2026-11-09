import collections
import os
import subprocess
import threading
import time
import uuid

from setup_core import cage_argv

from . import sandbox
from .proc import FLAGS, kill_tree

TAIL = 8000


def run(command, workdir, rt, *, writable, timeout_s, cancel) -> dict:
    name = f'varic-bg-{uuid.uuid4().hex[:12]}'
    if rt:
        mode = '' if writable else ',readonly'
        argv = [rt.bin, 'run', '--rm', '-i', '--name', name, '--label', sandbox.LABEL, '--network', 'none',
                *cage_argv.hardening_args(pids=512, mem_mb=4096, cpus='2', tmp_mb=1024),
                '--tmpfs', '/tmp/home:rw,exec,size=1024m,mode=1777', '--env', 'HOME=/tmp/home',
                '--mount', f'type=bind,source={workdir},target={sandbox.WORK}{mode}',
                '--workdir', sandbox.WORK, *sandbox.user(rt), sandbox.tag(), 'sh', '-c', command]  # fmt: skip
    proc = subprocess.Popen(argv if rt else command, shell=not rt, cwd=None if rt else workdir,
                            stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                            creationflags=FLAGS, start_new_session=os.name != 'nt')  # fmt: skip
    tail = collections.deque(maxlen=500)
    reader = threading.Thread(
        target=lambda: tail.extend(line.decode(errors='replace') for line in proc.stdout),
        daemon=True,
    )
    reader.start()
    deadline, ended = time.monotonic() + timeout_s, 'finished'
    while proc.poll() is None:
        if cancel.is_set() or time.monotonic() > deadline:
            ended = 'was stopped' if cancel.is_set() else f'timed out after {timeout_s // 60} min'
            kill_tree(proc)
            if rt:
                subprocess.run(
                    [rt.bin, 'rm', '-f', name], capture_output=True, timeout=30, creationflags=FLAGS
                )
            break
        time.sleep(1)
    proc.wait(timeout=30)
    reader.join(timeout=5)
    return {'exit': proc.returncode, 'ended': ended, 'output': ''.join(tail)[-TAIL:]}
