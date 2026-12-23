from __future__ import annotations

import dataclasses
import logging
import os
import shutil
import signal
import subprocess
import threading
import time

from . import config, otel

log = logging.getLogger('varic.host_agent')

AMBIENT_ENV = 'VARIC_ALLOW_AMBIENT_AUTH'

#: Every vendor credential (and base URL) a model CLI reads from the environment: a project
#: runs on its own credential, never this machine's (R577).
MODEL_ENV = (
    'ANTHROPIC_API_KEY',
    'ANTHROPIC_AUTH_TOKEN',
    'ANTHROPIC_BASE_URL',
    'CLAUDE_CODE_OAUTH_TOKEN',
    'OPENAI_API_KEY',
    'OPENAI_BASE_URL',
    'CODEX_API_KEY',
    'GEMINI_API_KEY',
    'GOOGLE_API_KEY',
    'GOOGLE_GENERATIVE_AI_API_KEY',
    'GOOGLE_APPLICATION_CREDENTIALS',
    'OPENROUTER_API_KEY',
    'VARIC_ENDPOINT_KEY',
)

CLI_HOME_PREFIX = 'varic-claude-'

MIN_FREE_GB = 1

KILL_AFTER_S = 2.0
EXIT_BY_S = 3.5
CLOSERS_GRACE_S = 0.25


def seal_env(environ=None) -> list:
    """Drop every vendor credential from this process's environment, unless the developer opted
    into this machine's own logins (VARIC_ALLOW_AMBIENT_AUTH, development only). The host
    token is dropped either way."""
    environ = os.environ if environ is None else environ
    ambient = (environ.get(AMBIENT_ENV) or '').strip().lower() in ('1', 'true', 'yes')
    names = (config.TOKEN_ENV,) if ambient else (*MODEL_ENV, AMBIENT_ENV, config.TOKEN_ENV)
    return [n for n in names if environ.pop(n, None) is not None]


def local_config(cfg, environ=None):
    environ = os.environ if environ is None else environ
    if environ.get(config.MIN_FREE_ENV):
        return cfg
    return dataclasses.replace(cfg, min_free_gb=MIN_FREE_GB)


def _ledger(cfg) -> str:
    return os.path.join(cfg.workspace_root, 'setups')


def note(cfg, work_id: int, repo: str, home: str = '') -> None:
    os.makedirs(_ledger(cfg), exist_ok=True)
    with open(os.path.join(_ledger(cfg), str(work_id)), 'w', encoding='utf-8') as fh:
        fh.write(f'{repo}\n{home}')


def drop_home(home: str) -> None:
    if os.path.basename(home).startswith(CLI_HOME_PREFIX) and os.path.isabs(home):
        shutil.rmtree(home, ignore_errors=True)


def forget(cfg, work_id: int) -> None:
    try:
        os.unlink(os.path.join(_ledger(cfg), str(work_id)))
    except OSError:
        pass


def prune(cfg) -> list:
    from setup_engine import agent as setup_agent

    gone = []
    try:
        names = os.listdir(_ledger(cfg))
    except OSError:
        return gone
    for name in names:
        path = os.path.join(_ledger(cfg), name)
        try:
            with open(path, encoding='utf-8') as fh:
                repo, _, home = fh.read().strip().partition('\n')
            if repo and os.path.isdir(repo):
                gone += setup_agent.prune_leftovers(repo)
            drop_home(home)
            os.unlink(path)
        except Exception:
            log.warning('setup leftovers named by %s not pruned', path, exc_info=True)
    if gone:
        log.info('removed %s setup worktree(s) a previous run left behind', len(gone))
    return gone


def _signal(pids, sig) -> None:
    for pid in pids:
        try:
            os.kill(pid, sig)
        except OSError:
            pass


def stop(kill_after_s: float = KILL_AFTER_S, exit_by_s: float = EXIT_BY_S) -> None:
    """List the tree before signalling: a child in its own session is a descendant only
    while its parent lives."""
    from . import setup_unit_local

    if os.name == 'nt':  # no process groups: end this whole tree, this process with it
        for conv in list(setup_unit_local.OPEN.values()):
            conv.quit()
        subprocess.run(['taskkill', '/F', '/T', '/PID', str(os.getpid())], capture_output=True)
        return
    from proc_core import proctree

    began = time.monotonic()
    own = os.getpgid(0)
    pids, groups = proctree.tree(os.getpid())
    convs = list(setup_unit_local.OPEN.values())
    closers = list(setup_unit_local.CLOSING.values())
    for conv in convs:
        conv.quit()
    _signal(pids, signal.SIGTERM)
    while time.monotonic() - began < kill_after_s and any(proctree._alive(p) for p in pids):
        time.sleep(0.05)
    for group in groups:
        if group != own:
            try:
                os.killpg(group, signal.SIGKILL)
            except OSError:
                pass
    _signal(pids, signal.SIGKILL)
    for conv in convs:
        conv.torn.wait(max(0.0, began + exit_by_s - time.monotonic()))
    for closer in closers:
        closer.join(max(CLOSERS_GRACE_S, began + exit_by_s - time.monotonic()))
    proctree.release()


def main(cfg, agent_cls) -> int:
    sealed = seal_env()
    if sealed:
        log.info('ignoring %s from the environment: a project runs on its own', ', '.join(sealed))
    cfg = local_config(cfg)
    os.makedirs(cfg.workspace_root, exist_ok=True)
    agent = agent_cls(cfg, local=True)

    def leave(code: int) -> None:
        try:
            otel.flush()
            stop()
        finally:
            os._exit(code)

    def on_signal(_signum, _frame):
        if agent.stopping:
            return
        agent.stopping = True
        agent.wake.set()
        threading.Thread(target=leave, args=(0,), name='local-stop').start()

    signal.signal(signal.SIGTERM, on_signal)
    signal.signal(signal.SIGINT, on_signal)
    code = 1
    try:
        code = agent.run_local()
    finally:
        if not agent.stopping:
            agent.stopping = True
            leave(code)
    threading.Event().wait(EXIT_BY_S + 1)
    return code
