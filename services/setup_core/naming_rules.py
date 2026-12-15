"""Whether the repository insists on an issue key, read from its own files as DATA: a commitlint
config whose references rule names key prefixes, a husky commit-msg hook, and GitHub workflow
steps that lint the pull request title, the branch name or the commits (a PR-title action, a
Jira lint, a `run:` that tests `pull_request.title` or `head_ref` against a key pattern).

What setup reports is a SUGGESTION for Workspace settings › Naming (`{pattern, required_in}`,
the same as a refused push leaves); Varic never turns the rule on by itself.

Nothing is executed and an include is never followed: a JS config is text here. Every file goes
through `runtimes_files.read` (a regular file, no symlink, at most 256 KB), at most `MAX_FILES`.
Stdlib leaf.
"""

from __future__ import annotations

import os
import re
import stat

from setup_core import runtimes_files as files

MAX_FILES = 40
PLACES = ('branch', 'pr_title', 'commits')
GENERIC = '[A-Z][A-Z0-9]+-\\d+'
_DIGIT = r'(?:\\{1,2}d|\[0-9\])'
#: A key's own prefix written into a pattern: `UF-\d+`, `PROJ-[0-9]+`.
_LITERAL = re.compile(r'(?<![A-Za-z0-9_\[\\])([A-Z][A-Z0-9_]{1,30})-' + _DIGIT)
#: Any project's key: `[A-Z]+-\d+`, `[A-Z]{2,}-[0-9]+`, `[A-Z][A-Z0-9]+-\d+`.
_CLASS = re.compile(r'\[A-Z[^\]\s]{0,10}\][^\s\'"`]{0,20}?-' + _DIGIT)
_COMMITLINT = (
    'commitlint.config.js', 'commitlint.config.cjs', 'commitlint.config.mjs',
    'commitlint.config.ts', '.commitlintrc', '.commitlintrc.json', '.commitlintrc.yml',
    '.commitlintrc.yaml', '.commitlintrc.js', '.commitlintrc.cjs', '.commitlintrc.mjs',
    '.commitlintrc.ts',
)  # fmt: skip
_REFS = re.compile(r'references-empty[\'"]?\s*:\s*\[\s*2\s*,\s*[\'"]?never')
_PREFIXES = re.compile(r'issuePrefixes[\'"]?\s*:\s*\[([^\]]*)\]')
_STEP = re.compile(r'\n(?=[ \t]*-[ \t])')
#: An action that lints for an issue key by name (cleartax/jira-lint and its kin): a GitHub
#: action's name, not a tracker Varic talks to.
_KEY_LINT = re.compile(r'jira')
_USES = re.compile(r'uses:\s*[\'"]?([\w.-]+/[\w./-]+)')


def keys(text: str) -> tuple[list, bool]:
    """`(prefixes, any)`: the literal key prefixes a pattern in `text` names, and whether any
    key-shaped pattern is there at all."""
    found = list(dict.fromkeys(_LITERAL.findall(text)))
    return found, bool(found or _CLASS.search(text))


def _commitlint(text: str) -> tuple[list, bool]:
    named, shaped = keys(text)
    if _REFS.search(text) and (m := _PREFIXES.search(text)):
        given = re.findall(r'[\'"]([A-Z][A-Z0-9_]{1,30})-[\'"]', m.group(1))
        named, shaped = list(dict.fromkeys([*named, *given])), shaped or bool(given)
    return named, shaped


def _places(step: str) -> list:
    """What a workflow step checks: by its action's name, else by what its script reads."""
    m = _USES.search(step)
    act = m.group(1).lower() if m else ''
    if act:
        out = ['branch'] * ('branch' in act) + ['commits'] * ('commit' in act)
        if any(w in act for w in ('title', 'pull-request', 'pr-lint', 'pr_lint')):
            out.append('pr_title')
        return out or ['branch'] * bool(_KEY_LINT.search(act))
    reads = step.lower()
    return ['branch'] * any(w in reads for w in ('head_ref', 'head.ref')) + ['pr_title'] * (
        'pull_request.title' in reads
    )


def _workflows(root: str) -> list:
    rel = '.github/workflows'
    try:
        names = sorted(os.listdir(os.path.join(root, rel)))
    except OSError:
        return []
    out = []
    for n in names:
        if n.endswith(('.yml', '.yaml')):
            try:
                if stat.S_ISREG(os.lstat(os.path.join(root, rel, n)).st_mode):
                    out.append(f'{rel}/{n}')
            except OSError:
                continue
    return out


def detect(root: str) -> dict:
    """`{pattern, required_in}` when the repository insists on an issue key, else {}."""
    named, places, shaped = [], set(), False

    def saw(found, any_key, where):
        nonlocal shaped
        if any_key and where:
            named.extend(found)
            places.update(where)
            shaped = True

    paths = [*_COMMITLINT, 'package.json', '.husky/commit-msg', *_workflows(root)][:MAX_FILES]
    for rel in paths:
        text = files.read(root, rel) or ''
        if rel == 'package.json':
            at = text.find('"commitlint"')
            text = text[at:] if at >= 0 else ''
        if not text:
            continue
        if rel in _COMMITLINT or rel == 'package.json':
            saw(*_commitlint(text), ['commits'])
        elif rel == '.husky/commit-msg':
            saw(*keys(text), ['commits'])
        else:
            for step in _STEP.split(text):
                act = _USES.search(step)
                found, any_key = keys(step)
                saw(
                    found,
                    any_key or bool(act and _KEY_LINT.search(act.group(1).lower())),
                    _places(step),
                )
    if not shaped:
        return {}
    named = list(dict.fromkeys(named))
    pattern = (
        f'{named[0]}-\\d+'
        if len(named) == 1
        else f'(?:{"|".join(named)})-\\d+'
        if named
        else GENERIC
    )
    return {'pattern': pattern, 'required_in': [p for p in PLACES if p in places]}
