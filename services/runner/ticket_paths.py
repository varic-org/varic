"""The ticket's file paths, checked against the repo before the worker reads them.

Guards against tickets that hard-code a path that doesn't exist (the GE-135 bug:
`…/ProjectsPage/ProjectsPage.tsx` when the real file is `…/ProjectsPage.tsx`).

A PATH THE TICKET CREATES IS NOT WRONG. "Create `src/pages/Login.tsx`" names a file that
does not exist yet. Calling it a path issue ("does NOT exist … search for the intended file
before concluding") told a model to hunt for a file it was meant to write, and the block note
then blamed the ticket. A path is one to create when the line naming it, or the heading it
sits under, says so: create, new, scaffold, add a file, or an acceptance line that it exists.
"""

import os
import re
import subprocess
from collections import defaultdict

_PATH = re.compile(r'[\w.-]*/[\w./-]*\.(?:tsx?|py|json|css)')
_CREATE = re.compile(
    r'\b(?:creat\w*|new|scaffold\w*|add(?:s|ed|ing)?\s+(?:an?\s+|the\s+)?(?:new\s+)?file|exists)\b',
    re.IGNORECASE,
)
_HEADING = re.compile(r'^\s*(?:#+\s|\*\*[^*]+\*\*\s*:?\s*$)')


def to_create(raw: str) -> set[str]:
    """Paths the ticket asks to be created, as written in it."""
    found: set[str] = set()
    heading = ''
    for line in raw.splitlines():
        if _HEADING.match(line):
            heading = line
        if _CREATE.search(line) or _CREATE.search(heading):
            found.update(_PATH.findall(line))
    return found


def resolve(ticket: dict, cwd: str) -> tuple[str, list[str]]:
    """Returns (note_for_worker_prompt, unresolved_paths). For each referenced path that
    doesn't exist, the real file is located by basename via `git ls-files`; the note tells
    the worker the real path so it doesn't anchor on the wrong one. unresolved_paths have no
    basename match at all (used for a diagnostic block note — Guard 3). A path the ticket
    creates is neither: its `  + ` line tells the worker to create it."""
    raw = ticket.get('raw_markdown', '') or ''
    candidates = set(_PATH.findall(raw))
    if not candidates:
        return '', []
    try:
        tracked = subprocess.run(
            ['git', 'ls-files'], cwd=cwd, capture_output=True, text=True, timeout=20
        ).stdout.splitlines()
    except (subprocess.TimeoutExpired, OSError):
        return '', []
    tracked_set = set(tracked)
    by_base: dict[str, list[str]] = defaultdict(list)
    for f in tracked:
        by_base[os.path.basename(f)].append(f)
    creates = to_create(raw)

    corrections: list[tuple[str, str]] = []
    unresolved: list[str] = []
    new: list[str] = []
    for cand in sorted(candidates):
        norm = cand.lstrip('./')
        if norm in tracked_set or os.path.exists(os.path.join(cwd, norm)):
            continue  # path is real — nothing to fix
        if cand in creates:
            new.append(cand)
            continue
        matches = by_base.get(os.path.basename(norm), [])
        if matches:
            corrections.append((cand, ' OR '.join(matches[:3])))
        else:
            unresolved.append(cand)

    if not corrections and not unresolved and not new:
        return '', []
    lines = [
        f'  - `{wrong}` does NOT exist — the real file is `{real}`. Use the real path.'
        for wrong, real in corrections
    ]
    lines += [
        f'  - `{u}` does NOT exist and no file of that name was found — '
        'search for the intended file/symbol before concluding there is nothing to do.'
        for u in unresolved
    ]
    lines += [
        f'  + `{n}` does not exist yet — the ticket asks you to create it. Create it at '
        'exactly that path.'
        for n in new
    ]
    note = (
        "PATH CHECK — the ticket's file paths were verified against this repo:\n"
        + '\n'.join(lines)
        + '\n\n'
    )
    return note, unresolved
