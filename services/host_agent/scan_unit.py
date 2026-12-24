"""The rulebook scan: one read-only model turn over a project's code that writes down its
conventions. The turn gets read tools only (`TOOLS`), no network, and a read-only mount when it
runs in the sandbox; its answer is the Markdown between `<<<RULEBOOK>>>` and `<<<END>>>`.

On a worker the code is the project's reference clone, brought to the default branch first.
On the person's computer it is their own folder, read as it stands: nothing is fetched,
checked out or written there.
"""

from __future__ import annotations

import logging
import re
import shutil
from pathlib import Path

from agents_core import events, sandbox, turn
from agents_core.harnesses import HARNESSES
from agents_core.routing import READ_ONLY as TOOLS
from llm_core.runtime.scrub import sanitize_error

from . import agent_unit, executor, executor_git, ref_clone
from . import work as units

log = logging.getLogger('varic.host_agent')

KINDS = ('rulebook_scan',)
BRIEF = Path(__file__).with_name('rules_scan.md')

NOTHING_FOUND = 'the scan found no rules: the repository may have too little code yet'
UNREADABLE = 'could not read the rules from the scan output'
NO_MODEL = 'no model is selected for this scan'


class ScanFailed(RuntimeError):
    pass


def prompt() -> str:
    return (
        f'{BRIEF.read_text(encoding="utf-8").strip()}\n\n'
        '## Output\n'
        'Print the rules as the LAST thing you output, between these markers and nothing '
        'else:\n\n'
        '<<<RULEBOOK>>>\n'
        '- First rule.\n'
        '- Second rule.\n'
        '<<<END>>>\n\n'
        'Explore the repository first, then print the block. Begin.\n'
    )


_OPEN = r'<{2,3}\s*RULEBOOK\s*>{2,3}'
_BLOCK = re.compile(rf'{_OPEN}((?:(?!{_OPEN}).)*?)<{{2,3}}\s*END\s*>{{2,3}}', re.DOTALL)


def parse(text: str) -> str | None:
    """The Markdown inside the markers, None when there is no block with anything in it.
    Models drop a bracket (`<<<RULEBOOK>>`) and echo the prompt's marker before the block, so
    the brackets are 2-3 each and the LAST non-empty block wins."""
    return next((m.strip() for m in reversed(_BLOCK.findall(text)) if m.strip()), None)


def failure(text: str) -> str:
    """Why a scan saved nothing. An empty block is an answer: the auditor found nothing."""
    return NOTHING_FOUND if _BLOCK.findall(text) else UNREADABLE


def _git(path: str, *args: str) -> str:
    try:
        return executor_git._git(path, list(args), 60).decode('utf-8', 'replace').strip()
    except executor_git.GitError:
        return ''


def local_baseline(folder: str) -> str:
    """The revision a scan of the person's own folder read: HEAD, with `-dirty` when the tree
    holds changes HEAD does not. Both commands only read (`--no-optional-locks` keeps `status`
    from rewriting `.git/index`). '' for a folder with no commit."""
    head = _git(folder, 'rev-parse', '--verify', '--quiet', 'HEAD')
    if head and _git(folder, '--no-optional-locks', 'status', '--porcelain'):
        return f'{head[:58]}-dirty'  # 58: the suffix still fits a 64-character column
    return head


class _Sink:
    """Keeps what the model wrote; reports each tool by name only, never file contents."""

    def __init__(self, pipe):
        self.pipe, self.said = pipe, []

    def step(self, kind, name, payload):
        if kind == 'model_text':
            self.said.append(payload.get('text') or '')
        elif kind in ('tool_call', 'status', 'error'):
            payload = events.scrub_step(kind, payload)
            frame = {'event': 'step', 'kind': kind, 'name': name}
            if kind != 'tool_call':
                frame['message'] = str(payload.get('message') or '')[:300]
            self.pipe.event(frame)

    def live(self, text):
        pass

    def started(self, harness, proc):
        pass

    def cancelled(self):
        return self.pipe.cancel.is_set()

    def waiting(self):
        return False


def _checkout(cfg, spec, local) -> tuple[str, str]:
    """(the folder to read, the revision it holds)."""
    if local:
        folder = spec.get('folder') or ''
        if not Path(folder).is_dir():
            raise ScanFailed(f'There is no folder at {folder} on this computer.')
        return folder, local_baseline(folder)
    root = executor.ref_root(cfg.workspace_root)(spec['project_id'])
    try:
        head = ref_clone.clone(root, units._remote(spec['github_repo']),
                               spec.get('default_branch') or '', token=spec.get('github_token') or '')  # fmt: skip
    except executor_git.GitError as exc:
        raise ScanFailed(exc.msg[:300]) from None
    return str(root), head


def scan(cfg, spec, pipe, runtime, local=False) -> dict:
    model = spec['agent'].get('model') or ''
    if not model:
        raise ScanFailed(NO_MODEL)
    folder, head = _checkout(cfg, spec, local)
    agent = {**spec['agent'], 'id': 0, 'instructions': '', 'tools': list(TOOLS), 'network': False,
             'sandbox': True, 'plain': True, 'workdir': folder}  # fmt: skip
    login = agent_unit._login(spec)
    sink = _Sink(pipe)
    if not local:
        agent_unit._image(runtime, sink)
    sandbox.RUN_DIR = Path(cfg.workspace_root, 'agents', 'run')
    sandbox.ON_BOX = not local
    harness = HARNESSES[login.harness]()
    home = Path(cfg.workspace_root, 'scans', str(spec['work_id']))
    home.mkdir(parents=True, exist_ok=True)
    try:
        # On a worker the turn runs in the sandbox or not at all. On the person's computer it
        # runs there when the sandbox is up, else beside the app on the same read tools.
        status, _, error, usage = turn.run(agent, prompt(), login, harness, str(home), sink,
                                           name=f'scan{spec["work_id"]}', required=not local)  # fmt: skip
    finally:
        harness.cleanup(str(home))
        shutil.rmtree(home, ignore_errors=True)
    if status == 'cancelled':
        raise ScanFailed('The scan was stopped.')
    text = '\n'.join(sink.said)
    if status != 'done':
        raise ScanFailed(error or 'The scan stopped before it finished.')
    found = parse(text)
    if found is None:
        raise ScanFailed(failure(text))
    return {'rules': found, 'head': head, 'usage': usage}


def run(cfg, client, work: dict, runtime, local=False) -> dict:
    work_id = work['work_id']
    pipe = units._Pipe(client, work_id)
    pipe.post(phase='scanning')
    pipe.start()
    try:
        spec = {**client.scan(work_id), 'work_id': work_id}
        found = scan(cfg, spec, pipe, runtime, local)
        payload = {'ok': True, 'commit': found['head'],
                   'detail': {'rules': found['rules'], 'usage': found['usage']}}  # fmt: skip
    except Exception as exc:
        if not isinstance(exc, ScanFailed):
            log.exception('rulebook scan %s failed', work_id)
        payload = {'ok': False, 'error': sanitize_error(exc)[:500], 'error_kind': 'scan_failed'}
    pipe.close()
    units._post(client, work_id, payload)
    return payload
