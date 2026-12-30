from __future__ import annotations

import logging
import re
import tempfile
import threading
import time
from hashlib import sha256
from pathlib import Path

from agents_core import (
    app_env,
    background,
    browser,
    events,
    memory,
    sandbox,
    sessions,
    trace,
    turn,
    worktrees,
)
from agents_core import login as logins
from agents_core.gate import Gate
from agents_core.harnesses import HARNESSES, Pi
from llm_core.runtime.scrub import sanitize_error
from setup_engine import container

from . import agent_pr, otel, workstream_unit
from . import work as units

FILES = 'files'

log = logging.getLogger('varic.host_agent')

KINDS = ('agents',)
SLOTS = 4
LIVE_S = 1.0
HOST_RUNS_OFF = ('This worker only runs agents in the sandbox. Its owner can allow host runs by '
                 're-running the installer with --allow-host-agents.')  # fmt: skip
_FOLDERS: dict = {}


class _Sink:
    def __init__(self, pipe):
        self.pipe, self.gate, self.harness, self.proc = pipe, None, None, None
        self._live_at = 0.0

    def step(self, kind, name, payload):
        payload = events.scrub_step(kind, payload)
        self.pipe.event({'event': 'step', 'kind': kind, 'name': name, 'payload': payload})

    def live(self, text):
        if not text or time.monotonic() - self._live_at >= LIVE_S:
            self._live_at = time.monotonic()
            self.pipe.event({'event': 'live', 'text': text})

    def started(self, harness, proc):
        self.harness, self.proc = harness, proc

    def cancelled(self):
        return self.pipe.cancel.is_set()

    def waiting(self):
        return bool(self.gate and self.gate.waiting())

    def heard(self, items):
        for item in items:
            if item.get('kind') == 'approval' and self.gate:
                asked = self.gate.pending.get(item['approval'])
                if item.get('always') and asked and asked['decision'] is None:
                    self.gate.rules = [
                        *self.gate.always(item['approval'], item['decision']),
                        *self.gate.rules,
                    ]
                try:
                    self.gate.resolve(item['approval'], item['decision'], bool(item.get('always')))
                except ValueError:
                    pass
            elif item.get('kind') == 'steer' and isinstance(self.harness, Pi) and self.proc:
                self.proc.send({'type': 'steer', 'message': item['message']})
                self.step('status', 'steer', {'message': item['message']})


def run(cfg, client, work: dict, runtime, local=False) -> dict:
    work_id = work['work_id']
    pipe = units._Pipe(client, work_id)
    pipe.post(phase='starting')
    pipe.start()
    try:
        spec = client.agent_turn(work_id)
        if version := spec.get('browser_install'):
            if version != browser.image_tag():
                raise RuntimeError('Upgrade the agent worker to install this browser version.')
            browser.install(sandbox.runtime())
            detail = {}
        elif spec.get('background'):
            detail = _background(cfg, spec, pipe, local)
        elif spec.get('workstream'):
            detail = _workstream(cfg, spec, local)
        else:
            if spec.get('varic_tools'):
                ask = lambda tool, args: client.agent_tool(work_id, tool, args)  # noqa: E731
                spec['tools'] = (
                    lambda tool, args: _tool_answer(agent_pr.call(ask, spec, tool, args)),
                    spec['varic_tools'],
                )
            if spec['agent'].get('approvals') == 'auto':
                spec['auto'] = lambda tool, text: _answer(
                    client.agent_decide(work_id, tool, text), 'probability'
                )
            detail = _turn(cfg, spec, pipe, runtime, local)
        payload = {'ok': True, 'detail': detail}
    except Exception as exc:
        log.exception('agent work %s failed', work_id)
        payload = {'ok': False, 'error': sanitize_error(exc)[:500], 'error_kind': 'agent_failed'}
    pipe.close()
    units._post(client, work_id, payload)
    return payload


def _answer(answer, key='text'):
    if answer.get('error'):
        raise ValueError(answer['error'])
    return answer[key]


def _tool_answer(answer):
    text = _answer(answer)
    if answer.get('media'):
        from agents_core.slack_media import frames

        return frames(text, answer['media'])
    return answer if answer.get('images') else text


SETTING_UP = 'Setting up the sandbox on this server. This happens once and takes about a minute.'
NO_TREE = (
    'This workstream could not get its own copy of the project to work in, so nothing ran. '
    'The project folder must be a git repository with at least one commit.'
)


def _turn(cfg, spec, pipe, runtime, local=False):
    if not (local or spec['agent'].get('sandbox', True) or cfg.allow_host_agents):
        raise RuntimeError(HOST_RUNS_OFF)
    sink = _Sink(pipe)
    workdir = _folder(cfg, spec, local)
    others = (
        ''
        if local and spec.get('folder')
        else _others(cfg, spec, workdir, spec['agent'].get('sandbox', True))
    )
    agent = {**spec['agent'], 'id': spec['agent_id'], 'workdir': workdir,
             'start': spec.get('start')}  # fmt: skip
    if spec.get('github_repo') and spec.get('github_token'):
        agent['git_token'] = spec['github_token']
    login = _login(spec)
    if agent.get('sandbox', True) and not local:
        _image(runtime, sink)
    sandbox.RUN_DIR = Path(cfg.workspace_root, 'agents', 'run')
    sandbox.ON_BOX = not local
    required = not local or _set_up(cfg)
    harness = HARNESSES[login.harness]()
    chat = Path(workdir, worktrees.DIR, f'{spec["agent_id"]}-{spec["session"]}')
    if spec.get('start') and spec.get('github_token') and not chat.exists():
        _fetch(workdir, spec['start'], spec['github_token'])
    own_envs = bool(local and spec.get('folder') and spec.get('checkpoint'))
    agent, tree = worktrees.use(agent, spec['session'], sink, required, own_envs)
    if spec.get('checkpoint') and not tree:
        raise RuntimeError(NO_TREE)
    marks = bool(tree and spec.get('checkpoint'))
    spec['workdir'], spec['repos_root'] = agent['workdir'], workdir  # open_pull_request's
    root = Path(cfg.workspace_root, 'agents', str(spec['agent_id']))
    home = root / 'chats' / str(spec['session'])
    home.mkdir(parents=True, exist_ok=True)
    resume = (
        None if spec.get('fresh') else sessions.resume_id(home, login.harness, agent['workdir'])
    )
    prompt = spec['prompt'] if resume else sessions.with_history(spec['prompt'], spec['history'])
    prompt += others + attach(home, spec.get('files'), boxed=agent.get('sandbox', True))
    mem = root / 'memory'
    memory.prepare(mem, home, spec.get('memory'))
    told = memory.brief(mem, home, fresh=not resume, boxed=agent.get('sandbox', True),
                        steady=bool(spec.get('checkpoint')))  # fmt: skip
    given, left = app_env.split(spec.get('app_env'), login.harness)
    if said := app_env.said(given, left):
        sink.step('status', 'environment', {'message': said})
    told = '\n\n'.join(filter(None, [told, app_env.brief(given)]))
    agent = {**agent, 'memory': str(mem), 'steps': bool(marks), 'app_env': given,
             'instructions': '\n\n'.join(filter(None, [agent.get('instructions'), told]))}  # fmt: skip
    sink.gate = Gate(agent.get('rules'), sink.step)
    sink.gate.auto = spec.get('auto')
    sink.gate.allow_all = spec['agent'].get('approvals') == 'all'
    sink.gate.each = bool(spec.get('checkpoint')) and spec['agent'].get('approvals', 'ask') == 'ask'
    pipe.on_inbox = sink.heard
    pipe.fast = sink.waiting
    try:
        traced = trace.start(otel.tracer(), agent_id=spec['agent_id'], agent_name=agent.get('name') or '',
                             session=spec['session'], turn_id=spec['turn_id'], source=spec.get('source') or '',
                             harness=login.harness, provider=login.provider, model=agent.get('model') or None)  # fmt: skip
        saved = {}
        status, final, error, usage = turn.run(
            agent, prompt, login, harness, str(home), sink,
            resume=resume, gate=sink.gate.token, name=f'w{spec["turn_id"]}', required=required,
            tools=spec.get('tools'), trace=traced,
        )  # fmt: skip
    finally:
        sink.gate.close()
        harness.cleanup(str(home))
        if harness.session_id:
            sessions.save(home, login.harness, harness.session_id, agent['workdir'])
        if marks:
            saved = _checkpoint(agent, tree, spec, sink, required)
        if tree:
            worktrees.tidy(agent, tree, sink, required, quiet=marks)
    out = {'status': status, 'final': final, 'error': error or '', 'usage': usage,
           'checkpoint': saved}  # fmt: skip
    given, renewed = login.files.get('auth.json'), getattr(harness, 'auth_after', '')
    if given and renewed and renewed != given and '"tokens"' in renewed:
        out['codex_auth'] = renewed
    return out


def _checkpoint(agent, tree, spec, sink, required) -> dict:
    """The turn's changes as one saved step; a failure to save never fails the turn."""
    try:
        return worktrees.step(agent['mount'], tree, spec.get('checkpoint_message') or '',
                              boxed=agent.get('sandbox', True), required=required)  # fmt: skip
    except Exception as exc:
        sink.step('status', 'worktree', {'message': f'Step not saved: {sanitize_error(exc)}'})
        return {}


def _fetch(path, branches, token) -> None:
    """A chat forks from its workstream's branch when GitHub has it: bring those branches into
    the clone. One that is not there yet is skipped (the chat then forks from the next)."""
    git = units.executor_git
    for name in branches:
        try:
            ref = git.rev(name)
            with git.credential(token) as auth:
                git._git(path, ['fetch', '--quiet', 'origin',
                                f'+refs/heads/{ref}:refs/remotes/origin/{ref}'], 300,
                         protocols=git.SYNC_PROTOCOLS, auth=auth)  # fmt: skip
        except git.GitError as exc:
            log.info('agent checkout %s: branch %s not fetched: %s', path, name, str(exc)[:200])


def _workstream(cfg, spec, local) -> dict:
    if not (local or spec['agent'].get('sandbox', True) or cfg.allow_host_agents):
        raise RuntimeError(HOST_RUNS_OFF)
    sandbox.ON_BOX = not local
    return workstream_unit.run(spec, _folder(cfg, spec, local), not local or _set_up(cfg))


def _set_up(cfg) -> bool:
    mark = Path(cfg.workspace_root, 'agents', 'sandbox-set-up')
    if not mark.exists() and (rt := sandbox.runtime()) and sandbox.has_image(rt):
        mark.parent.mkdir(parents=True, exist_ok=True)
        mark.touch()
    return mark.exists()


def _background(cfg, spec, pipe, local) -> dict:
    boxed = spec['agent'].get('sandbox', True)
    if not (local or boxed or cfg.allow_host_agents):
        raise RuntimeError(HOST_RUNS_OFF)
    workdir = _folder(cfg, spec, local)
    if not (local and spec.get('folder')):
        _others(cfg, spec, workdir, boxed)
    sandbox.ON_BOX = not local
    rt = worktrees._box(boxed, not local or _set_up(cfg), log.info)
    job = spec['background']
    writable = bool(set(spec['agent'].get('tools') or []) & sandbox.WRITES)
    return background.run(job['command'], workdir, rt, writable=writable,
                          timeout_s=job['timeout_s'], cancel=pipe.cancel)  # fmt: skip


def _login(spec):
    given = spec['login']
    if token := given.get('llm_token'):  # off this computer: Varic's relay, never a key (R435)
        url = given['llm_base_urls'][given['provider']]
        if given['provider'] == 'endpoint':
            return logins.endpoint(url, token, spec['agent']['model'], given.get('wire', ''))
        return logins.from_key(given['provider'], token, base_url=url)
    if given['provider'] == 'endpoint':
        server = given.get('endpoint') or {}
        return logins.endpoint(
            server['base_url'], server.get('token', ''), spec['agent']['model'],
            server.get('wire', ''),
        )  # fmt: skip
    if given.get('oauth'):
        return logins.Login('claude', 'anthropic', {'CLAUDE_CODE_OAUTH_TOKEN': given['oauth']})
    if given.get('codex_auth'):
        return logins.Login('codex', 'openai', files={'auth.json': given['codex_auth']})
    return logins.from_key(given['provider'], given['key'], given.get('base_url', ''))


def _folder(cfg, spec, local) -> str:
    if not (local and spec.get('folder')):
        return _workdir(cfg, spec)
    if not Path(spec['folder']).is_dir():
        raise RuntimeError(f'There is no folder at {spec["folder"]} on this computer.')
    return spec['folder']


def _workdir(cfg, spec) -> str:
    """The folder a turn works in when Varic names none: a clone of the project's repo, or, for an
    agent with no project, a scratch folder of its own beside its chats and memory."""
    if spec.get('project_id') is None:
        path = Path(cfg.workspace_root, 'agents', str(spec['agent_id']), 'work')
    else:
        mirror = container.mirror_path(cfg.workspace_root, project_id=spec['project_id'])
        path = Path(mirror).parent / 'agents' / str(spec['agent_id'])
    with _FOLDERS.setdefault(spec['agent_id'], threading.Lock()):
        repo, token = spec.get('github_repo'), spec.get('github_token')
        if not repo:
            path.mkdir(parents=True, exist_ok=True)
            return str(path)
        if not token:
            raise RuntimeError(
                f'The project is linked to {repo}, but no GitHub credential is available to '
                'clone it. Connect GitHub for this project or its workspace, then run again.'
            )
        if (path / '.git').is_dir():
            try:
                remote = units.executor_git._git(path, ['remote', 'get-url', 'origin'], 30)
            except units.executor_git.GitError:
                remote = b''
            if remote.decode(errors='replace').strip() == units._remote(repo):
                return _refresh(str(path), token, spec.get('default_branch'))
        repo_key = sha256(repo.lower().encode()).hexdigest()[:24]
        checkout = path.with_name(f'{path.name}-repo-{repo_key}')
        if checkout.is_dir():
            return _refresh(str(checkout), token, spec.get('default_branch'))
        path.parent.mkdir(parents=True, exist_ok=True)
        where = {'project_id': spec['project_id'], 'work_id': 0,
                 'github_repo': repo, 'default_branch': spec.get('default_branch')}  # fmt: skip
        with tempfile.TemporaryDirectory(dir=path.parent) as staging:
            staged = Path(staging) / 'checkout'
            units.checkout(
                cfg,
                work=where,
                token=token,
                workspace=str(staged),
                clone=True,
                mirror_scope=repo_key,
            )
            staged.rename(checkout)
        return str(checkout)


def _refresh(path: str, token: str, branch: str | None) -> str:
    """A reused checkout, brought up to date before the turn: fetched, and a clean tree whose
    commits are all on GitHub moved to the default branch's tip. Seen live 2026-12-15: an agent
    sat on last week's branch and never saw the file it was asked about. Work not yet pushed
    (an edit, or a commit only here) stays where it is, and untracked files (`.venv/`) go along; a failed fetch leaves the tree as it was."""
    git = units.executor_git
    try:
        with git.credential(token) as auth:
            git._git(path, ['fetch', '--quiet', '--prune', 'origin'], 300,
                     protocols=git.SYNC_PROTOCOLS, auth=auth)  # fmt: skip
        if git._git(path, ['status', '--porcelain', '--untracked-files=no'], 30).strip():
            return path
        if git._git(path, ['rev-list', '--max-count=1', 'HEAD', '--not', '--remotes=origin'], 30):
            return path
        tip = f'origin/{branch}' if branch else 'origin/HEAD'
        git._git(path, ['checkout', '--quiet', '--detach', tip], 60)
    except git.GitError as exc:
        log.warning('agent checkout %s not refreshed: %s', path, str(exc)[:200])
    return path


def _others(cfg, spec, base, boxed) -> str:
    """The agent's other repos, cloned under `base/.repos/<owner>__<name>` (inside what the sandbox
    mounts, and kept out of the checkout's own git status). -> a line for the prompt saying where
    each is, or why one could not be cloned: the first repo is the folder itself, and a turn that
    cannot get it fails, but a missing extra must not stop the work."""
    first = (spec.get('github_repo') or '').lower()
    names = [n for n in spec.get('github_repos') or [] if n.lower() != first]
    token = spec.get('github_token')
    if not (names and token and Path(base, '.git').is_dir()):
        return ''
    folder = Path(base, '.repos')
    said = []
    with _FOLDERS.setdefault(spec['agent_id'], threading.Lock()):
        folder.mkdir(exist_ok=True)
        exclude = Path(base, '.git', 'info', 'exclude')
        exclude.parent.mkdir(exist_ok=True)
        kept = exclude.read_text('utf-8', errors='replace') if exclude.exists() else ''
        if '/.repos/' not in kept:
            exclude.write_text(f'{kept}\n/.repos/\n', encoding='utf-8')
        for name in names:
            dest = folder / name.replace('/', '__')
            if not dest.is_dir():
                where = {'project_id': spec['project_id'], 'work_id': 0, 'github_repo': name,
                         'default_branch': None}  # fmt: skip
                try:
                    with tempfile.TemporaryDirectory(dir=folder) as staging:
                        staged = Path(staging) / 'checkout'
                        units.checkout(
                            cfg,
                            work=where,
                            token=token,
                            workspace=str(staged),
                            clone=True,
                            mirror_scope=sha256(name.lower().encode()).hexdigest()[:24],
                        )
                        staged.rename(dest)
                except Exception as exc:
                    log.warning('agent %s: could not clone %s: %s', spec['agent_id'], name, exc)
                    said.append(f'{name} (could not be cloned: {str(exc)[:120]})')
                    continue
            said.append(f'{sandbox.WORK}/.repos/{dest.name}' if boxed else str(dest))
    return '\n\n(Your other repositories are checked out at: ' + ', '.join(said) + ')'


def _image(runtime, sink) -> None:
    if runtime and not sandbox.has_image(runtime):
        sink.step('status', 'sandbox', {'message': SETTING_UP})
        sandbox.image(runtime)


def attach(home, files, *, boxed) -> str:
    import base64

    if not files:
        return ''
    folder = Path(home, FILES)
    folder.mkdir(exist_ok=True)
    said = []
    for f in files:
        name = Path(str(f.get('name') or 'file')).name.lstrip('.')
        name = re.sub(r'[<>:"/\\|?*\x00-\x1f]', '_', name) or 'file'
        reader = f.get('reader') or 'slack_read_file'  # a backend from before `reader` is Slack's
        by_id = f' (or {reader} with {f["file_id"]})' if f.get('file_id') else ''
        if f.get('error'):
            said.append(f'{name} (not sent: {f["error"]}{by_id})')
            continue
        Path(folder, name).write_bytes(base64.b64decode(f.get('data') or ''))
        said.append(
            (f'{sandbox.HOME}/{FILES}/{name}' if boxed else str(Path(folder, name))) + by_id
        )
    return (
        '\n\n(Files sent with this message, open them with your read tool: ' + ', '.join(said) + ')'
    )
