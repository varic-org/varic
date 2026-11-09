"""`resolver_core.seams.RepoTools` over the project's box: the resolver reads the code where
it lives, over `box_rpc`, instead of a clone on Varic.

`checkout(project, branch)` asks the box to `sync` the branch first and REFUSES rather than
substitutes: the executor fails a ref origin does not have, so a build never searches `main`
while its pull request says `Branch searched: feature`. No box, a switched-off box or no
channel is a `ResolverUnavailable` naming why -- the build fails with the sentence, it does
not run against nothing.

The four seam methods map onto the executor's `grep`, `read`, `list_dir` and `exists`. The box
answers in chat's words (`llm_core.tools`); this module turns those back into the seam's
shapes: `GrepHit`s from `path:line: text` lines, a numbered slice from a whole-file read.

A box search is BOUNDED (50 hits, a time budget, files too large to read) and says so in its
footer. Every such gap is remembered and answered by `unreadable_files`, the duck-typed probe
`resolver_core.evidence` reads: a count over an incomplete view is a floor, never "occurs
exactly once", so the band degrades instead of over-granting.
"""

from __future__ import annotations

import re

from resolver_core.repo_fs import MAX_LINE_CHARS, MAX_READ_LINES
from resolver_core.seams import GrepHit

from .. import box_rpc

SYNC_TIMEOUT_S = 60.0
_HIT = re.compile(r'^(?P<path>[^\[\s][^:]*):(?P<line>\d+): ?(?P<text>.*)$')
_GAP = re.compile(
    r'^\[(timeout|truncated)\]|could not be read and were skipped|searched only to the first'
)


class BoxRepoTools:
    def __init__(self, box, project_id: int):
        self.box, self.project_id = box, project_id
        self._gaps: list[str] = []

    def _call(self, op, args, timeout=8.0) -> dict:
        reply = box_rpc.call(self.box, op, {'project_id': self.project_id, **args}, timeout)
        if reply.get('ok'):
            return reply.get('data') or {}
        error = reply.get('error') or {}
        msg = error.get('msg') or f'The worker could not answer `{op}`.'
        if error.get('code') == 'notfound':
            raise FileNotFoundError(msg)
        raise ValueError(msg)

    def grep(self, pattern: str, *, glob: str | None = None, limit: int = 60) -> list[GrepHit]:
        text = str(self._call('grep', {'pattern': pattern}).get('text', ''))
        if text.startswith('[error]'):
            raise ValueError(text)
        selector = re.compile(glob) if glob else None
        hits = []
        for line in text.splitlines():
            m = _HIT.match(line)
            if m:
                if selector is None or selector.search(m['path']):
                    hits.append(
                        GrepHit(m['path'], int(m['line']), m['text'].strip()[:MAX_LINE_CHARS])
                    )
            elif line.startswith('[') and _GAP.search(line):
                gap = f'the worker search for {pattern!r} was incomplete: {line[:200]}'
                if gap not in self._gaps:
                    self._gaps.append(gap)
        hits.sort(key=lambda h: (h.path, h.line))
        return hits[:limit]

    def read_file(self, path: str, *, start: int = 1, end: int | None = None) -> str:
        data = self._call('read', {'path': path})
        text, outcome = str(data.get('text', '')), data.get('outcome')
        if outcome == 'error':
            if 'Nothing exists at' in text or 'is not a file' in text:
                raise FileNotFoundError(path)
            return f'(unreadable: {text.removeprefix("[error] ")})'
        start = max(1, int(start or 1))
        stop = start + MAX_READ_LINES - 1
        if end is not None:
            stop = min(int(end), stop)
        lines = text.splitlines()[start - 1 : stop]
        return '\n'.join(
            f'{n}\t{line.rstrip()[:MAX_LINE_CHARS]}' for n, line in enumerate(lines, start)
        )

    def unreadable_files(self, *, glob: str | None = None) -> list[str]:
        return list(self._gaps)

    def list_dir(self, path: str = '') -> list[str]:
        return list(self._call('list_dir', {'path': path}).get('entries') or [])

    def exists(self, path: str) -> bool:
        try:
            return bool(self._call('exists', {'path': path}).get('exists'))
        except ValueError:
            return False


def checkout(project, branch: str, unavailable):
    """Sync `branch` (or the project default) on the box and return tools over it. Every
    failure raises `unavailable(sentence)`."""
    box = project.box
    if box is None:
        raise unavailable(
            'No worker is connected to this project, so there is no copy of its code to search. '
            'Connect a worker on the project’s Your worker tab, then press Build again.'
        )
    if not box.enabled:
        raise unavailable(f'Worker offline: {box.name} is switched off, so nothing was searched.')
    wanted = (branch or '').strip() or project.default_branch
    try:
        reply = box_rpc.call(
            box, 'sync', {'project_id': project.id, 'ref': wanted}, timeout=SYNC_TIMEOUT_S
        )
    except box_rpc.BoxError as exc:
        raise unavailable(
            f'Worker offline: {exc} {box.name} holds this project’s code, so nothing was '
            'searched. Press Build again once it is back.'
        ) from exc
    if not reply.get('ok'):
        error = reply.get('error') or {}
        if error.get('code') == 'notfound':
            raise unavailable(
                f'The branch “{wanted}” does not exist on this repository. Nothing was '
                'searched, because searching the wrong branch and saying it was the right one '
                'is the one outcome worth failing for.'
            )
        raise unavailable(
            f'{box.name} could not check out “{wanted}”: {error.get("msg") or "no reason given"}'
        )
    return BoxRepoTools(box, project.id)
