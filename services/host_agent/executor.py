from __future__ import annotations

import json
import logging
import os
import threading
import time
from pathlib import Path

from llm_core import tools

from . import executor_git as g

audit = logging.getLogger('varic.host_agent.audit')

DEFAULT_DEADLINE_MS = 8000
SYNC_DEADLINE_MS = 60000
TREE_CAP = 8000
BATCH_MAX = 8
PATTERN_MAX = 1000
OPS = (
    'read',
    'grep',
    'tree',
    'list_dir',
    'exists',
    'head',
    'sync',
    'git_log',
    'git_show',
    'git_diff_stat',
    'git_blame',
    'git_changes',
    'git_default_branch',
    'git_branches',
    'batch',
)


class Refused(g.GitError):
    pass


def ref_root(workspace_root):
    base = Path(workspace_root) / 'projects'
    return lambda project_id: base / str(int(project_id)) / 'ref'


def _jail(root: Path, rel) -> tuple[str, str]:
    rel = str(rel or '')
    if '\x00' in rel:
        raise Refused('invalid', 'A path may not contain a NUL byte.')
    real_root = os.path.realpath(root)
    target = os.path.realpath(os.path.join(real_root, rel))
    try:
        inside = Path(target).relative_to(real_root)
    except ValueError:
        raise Refused('jail', f"'{rel[:200]}' is outside this project's code.") from None
    norm = os.path.normpath(rel) if rel else ''
    # Both spellings: what was ASKED for (`.GIT/config`, which a case-insensitive disk
    # opens as `.git/config` and realpath leaves as typed) and where it LANDED (a link
    # into `.git`). Any component, so a nested repo's or submodule's is covered too.
    if any(tools.is_dotgit(part) for part in (*inside.parts, *norm.split(os.sep))):
        raise Refused('jail', "'.git' is not part of the project's code.")
    return target, '' if norm == '.' else norm


def _read(root, rel):
    text, outcome = tools.read_file_outcome(rel, project_root=root)
    return {'text': text, 'outcome': outcome}


def _grep(root, args, rel):
    pattern = args.get('pattern')
    if not isinstance(pattern, str) or not pattern or len(pattern) > PATTERN_MAX:
        raise Refused('invalid', f'A search pattern is 1-{PATTERN_MAX} characters.')
    return {
        'text': tools.grep_code(
            pattern, extension=args.get('extension'), project_root=root, path=rel or None
        )
    }


def _tree(root, rel):
    text = tools.list_files(path=rel or None, project_root=root)
    if len(text) > TREE_CAP:
        text = text[:TREE_CAP] + (
            f'\n\n[truncated: the listing is {len(text):,} characters; only the first '
            f'{TREE_CAP:,} are shown — pass a subfolder as `path` to see the rest]'
        )
    return {'text': text}


def _list_dir(real, rel):
    if not os.path.isdir(real):
        raise Refused('notfound', f"'{rel or '.'}' is not a folder in this project.")
    return {
        'entries': sorted(
            e.name + ('/' if e.is_dir(follow_symlinks=False) else '')
            for e in os.scandir(real)
            if not tools.is_dotgit(e.name)
        )
    }


def _op(op, args, root: Path, secs):
    if op == 'head':
        return g.head(root, secs)
    if op == 'sync':
        return g.sync(root, args.get('ref'), secs)
    if op == 'git_default_branch':
        return g.default_branch(root, secs)
    if op == 'git_branches':
        return g.branches(root, secs)
    if op == 'git_diff_stat':
        return g.diff_stat(root, args.get('a'), args.get('b'), secs)
    real, rel = _jail(root, args.get('path'))
    if op == 'read':
        return _read(root, rel)
    if op == 'grep':
        return _grep(root, args, rel)
    if op == 'tree':
        return _tree(root, rel)
    if op == 'list_dir':
        return _list_dir(real, rel)
    if op == 'exists':
        return {'exists': os.path.exists(real)}
    if op == 'git_log':
        return g.log(root, rel, args.get('ref'), args.get('n'), secs)
    if op == 'git_show':
        return g.show(root, args.get('rev'), rel, secs)
    if op == 'git_changes':
        return g.changes(root, args.get('base'), args.get('head'), rel, secs)
    if op == 'git_blame':
        return g.blame(root, rel, args.get('start'), args.get('end'), args.get('ref'), secs)
    raise Refused('invalid', f'`{str(op)[:40]}` is not something this worker answers.')


def _within(fn, secs):
    box = {}

    def run():
        try:
            box['data'] = fn()
        except Exception as exc:
            box['exc'] = exc

    t = threading.Thread(target=run, daemon=True)
    t.start()
    t.join(secs)
    if t.is_alive():
        raise Refused('timeout', f'This worker did not answer within {secs:.1f}s.')
    if 'exc' in box:
        raise box['exc']
    return box['data']


def _one(op, args, *, root_resolver, assigned, deadline_ms, request_id):
    started = time.monotonic()
    project = args.get('project_id')
    try:
        if str(project) not in {str(a) for a in assigned}:
            raise Refused(
                'unassigned', f'Project {str(project)[:20]} is not assigned to this worker.'
            )
        if op == 'batch':
            data = _batch(
                args,
                root_resolver=root_resolver,
                assigned=assigned,
                deadline_ms=deadline_ms,
                request_id=request_id,
            )
        else:
            root = Path(root_resolver(project))
            if not root.is_dir():
                raise Refused('notfound', f'This worker has no copy of project {project} yet.')
            secs = deadline_ms / 1000
            data = _within(lambda: _op(op, args, root, secs), secs)
        reply, outcome = {'ok': True, 'data': data}, 'ok'
    except g.GitError as exc:
        reply, outcome = {'ok': False, 'error': {'code': exc.code, 'msg': exc.msg}}, exc.code
    except Exception as exc:
        reply, outcome = {'ok': False, 'error': {'code': 'failed', 'msg': str(exc)[:500]}}, 'failed'
    audit.info(
        'op=%s request=%s project=%s path=%s ref=%s ms=%d outcome=%s bytes=%d',
        op,
        request_id or '-',
        str(project)[:20],
        str(args.get('path') or '-')[:200],
        str(args.get('ref') or args.get('rev') or args.get('head') or '-')[:80],
        (time.monotonic() - started) * 1000,
        outcome,
        len(json.dumps(reply.get('data', ''))),
    )
    return reply


def _batch(args, *, deadline_ms, **kw):
    items = args.get('items')
    if not isinstance(items, list) or not 1 <= len(items) <= BATCH_MAX:
        raise Refused('invalid', f'A batch holds 1-{BATCH_MAX} ops.')
    end = time.monotonic() + deadline_ms / 1000
    results = []
    for item in items:
        op = item.get('op') if isinstance(item, dict) else None
        sub = dict(item.get('args') or {}) if op else {}
        sub['project_id'] = args.get('project_id')
        left = int((end - time.monotonic()) * 1000)
        if op == 'batch':
            results.append(
                {'ok': False, 'error': {'code': 'invalid', 'msg': 'A batch cannot hold a batch.'}}
            )
        elif left <= 0:
            results.append(
                {'ok': False, 'error': {'code': 'timeout', 'msg': 'The batch ran out of time.'}}
            )
        else:
            results.append(_one(op, sub, deadline_ms=left, **kw))
    return {'results': results}


def execute(op, args, *, root_resolver, assigned, deadline_ms=None, request_id=''):
    if not isinstance(args, dict):
        args = {}
    if deadline_ms is None:
        deadline_ms = SYNC_DEADLINE_MS if op == 'sync' else DEFAULT_DEADLINE_MS
    deadline_ms = max(1, min(int(deadline_ms), SYNC_DEADLINE_MS))
    return _one(
        op,
        args,
        root_resolver=root_resolver,
        assigned=assigned,
        deadline_ms=deadline_ms,
        request_id=request_id,
    )
