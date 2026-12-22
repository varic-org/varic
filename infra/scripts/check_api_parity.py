#!/usr/bin/env python3
"""The API surface the backend must serve: every path the UI calls, every endpoint the
runner contract names.

`apps/frontend` is compiled once and served by the one backend (`services/backend`, hosted
and desktop profiles). A feature that calls a route nothing serves is a button that 404s
with CI green, because lint + typecheck + build cannot see a runtime 404. And the runner
deploys on its own schedule, so an endpoint `docs/CONTRACT.md` promises and the backend no
longer declares is found by a box in the field.

Two checks:

  A. UI EXISTENCE — every `/api/devtools` and `/api/agent/workflow` path the frontend names,
     and the root `/api/version/` the frontend and the ops console call, is a route the
     backend declares. Method-blind: the scan reads URL strings and cannot
     reliably attribute a verb to them.
  B. CONTRACT SURFACE — every `METHOD /api/...` row in the tables of `docs/CONTRACT.md`
     (C1-C12, the pull-request token, the box contract) is declared, ON THAT METHOD.

What this cannot see: response shape, request bodies, query params, status codes, auth.
A route the UI builds by string concatenation is invisible to the scan; single-file
`const NAME = '/api/...'` bases ARE resolved. `MIN_UI_CALLS` and `MIN_CONTRACT_ROWS` fail
the gate if its own visibility collapses, so it degrades loudly instead of silently.

Deliberately static: no import of the app, no stack boot, no network. Exit 0 = both hold.
"""

from __future__ import annotations

import os
import re
import sys
from dataclasses import dataclass

from api_parity_declared import DECLARED_UNSERVED

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

UI_DIR = os.path.join('apps', 'frontend', 'src')
OPS_UI_DIR = os.path.join('apps', 'control-panel', 'src')
CONTRACT = os.path.join('docs', 'CONTRACT.md')
# A router's routes are DECLARED across sibling modules: a surface names a GLOBBED LIST,
# never an enumeration — named as ONE file a surface once read `routes: 0`.
_fam = lambda d, rx: tuple(  # noqa: E731
    f'{d}/{n}' for n in sorted(os.listdir(f'{ROOT}/{d}')) if re.fullmatch(rx, n)
)
DJANGO_DIR = os.path.join('services', 'backend', 'devtools')
DJANGO = os.path.join(DJANGO_DIR, 'api', '__init__.py')
DJANGO_ROUTES = (DJANGO, *_fam(os.path.join(DJANGO_DIR, 'api'), r'(?!__init__\.py$)\w+\.py'))
DJANGO_WORKFLOW = _fam(os.path.join('services', 'backend', 'agentbuilder'), r'api_workflow\w*\.py')
DJANGO_URLS = os.path.join('services', 'backend', 'config', 'urls.py')

#: The contract tables must still parse to at least this many rows (21 today).
MIN_CONTRACT_ROWS = 18


@dataclass
class Surface:
    """One UI-facing API surface and where the backend declares it.

    `prefix` is what to prepend to a DECORATOR path to get a full path. `anchors` are
    (file, literal) pairs asserting the mount has not moved — if it does, the comparison
    silently becomes meaningless, so the gate fails and names itself rather than reporting
    a false green. `min_ui_calls` is a floor on how many UI calls the scan must still see.
    `ui_dirs` are the source trees scanned for calls. A ROUTER's bare prefix is its mount
    (`const BASE = ...`), never a call; a surface that IS one route (`bare_is_route`) counts it.
    """

    name: str
    ui_prefix: str
    files: tuple
    prefix: str
    anchors: tuple
    min_ui_calls: int
    ui_dirs: tuple = (UI_DIR,)
    bare_is_route: bool = False


SURFACES = (
    Surface(
        name='devtools',
        ui_prefix='/api/devtools',
        files=DJANGO_ROUTES,
        prefix='/api/devtools',
        anchors=((DJANGO_URLS, 'api.add_router("/devtools", devtools_router'),),
        min_ui_calls=70,  # The floor catches a COLLAPSE, not a route deletion.
    ),
    Surface(
        name='workflow',
        ui_prefix='/api/agent/workflow',
        files=DJANGO_WORKFLOW,
        prefix='/api/agent/workflow',
        anchors=((DJANGO_URLS, 'api.add_router("/agent/workflow", workflow_router'),),
        min_ui_calls=12,  # 0 before this gate learned to resolve `const BASE`.
    ),
    # The root API's own public routes (rulebook §API): today only /api/version/, which the
    # web Settings page and the ops console both call.
    Surface(
        name='version',
        ui_prefix='/api/version/',
        files=(DJANGO_URLS,),
        prefix='/api',
        anchors=((DJANGO_URLS, "path('api/', api.urls)"),),
        min_ui_calls=1,
        ui_dirs=(UI_DIR, OPS_UI_DIR),
        bare_is_route=True,
    ),
)

# `@router.get('/p')`, or `@api.api_operation(['GET', 'HEAD'], '/p')` for several methods.
_DECORATOR_RE = re.compile(
    r'@(?:app|router|api)\.(?:(get|post|put|patch|delete)\(|api_operation\(\s*\[([^\]]*)\]\s*,)'
    r'\s*[\'"]([^\'"]+)[\'"]'
)
# A contract table row's endpoint cell: `| C1 | `GET /api/devtools/runner/next-job-v2/` | …`.
_CONTRACT_ROW_RE = re.compile(r'^\|[^\n`]*`(GET|POST|PUT|PATCH|DELETE) (/api/[^`\s]+)`', re.M)

# A quoted/template string body. Template literals are taken first so a `${...}` hole containing
# quotes (e.g. `${encodeURIComponent(token)}`) is consumed as ONE literal — a naive character
# class stops at the `(` and truncates the path, which is how an earlier throwaway version of this
# check reported a phantom mismatch on `/invitations/${...}/accept/`.
_LITERAL_RES = (
    re.compile(r'`((?:[^`\\]|\\.)*)`', re.S),
    re.compile(r"'((?:[^'\\\n]|\\.)*)'"),
    re.compile(r'"((?:[^"\\\n]|\\.)*)"'),
)

# `const BASE = '/api/agent/workflow'` — the workflow/skill/connection services build every one
# of their URLs off a base like this, so without resolving it the entire /api/agent surface
# reads as zero UI calls and the gate goes quietly blind. Deliberately narrow: same file, plain
# string literal, path-shaped.
_UI_CONST_RE = re.compile(r'^const ([A-Za-z_]\w*) = [\'"](/api/[^\'"]*)[\'"]', re.M)


def _read(rel: str) -> str:
    with open(os.path.join(ROOT, rel), encoding='utf-8', errors='replace') as fh:
        return fh.read()


def _sub_holes(text: str) -> str:
    """`${anything, even (nested) braces}` -> `*`, by brace matching rather than by regex."""
    out, i, n = [], 0, len(text)
    while i < n:
        if text.startswith('${', i):
            depth, j = 1, i + 2
            while j < n and depth:
                if text[j] == '{':
                    depth += 1
                elif text[j] == '}':
                    depth -= 1
                j += 1
            out.append('*')
            i = j
        else:
            out.append(text[i])
            i += 1
    return ''.join(out)


def normalize(path: str) -> str:
    """A comparable, parameter-blind, FULL-path route key."""
    p = _sub_holes(path).split('?', 1)[0].split('#', 1)[0]
    p = re.sub(r'\{[^}]*\}', '*', p)  # ninja `{project_id}` / `{int:id}`
    p = re.sub(r':[A-Za-z_]\w*', '*', p)  # react-router style `:id`
    p = re.sub(r'/{2,}', '/', p)
    return p.rstrip('/') or '/'


def _literals(text: str, prefix: str):
    """Every string literal in `text` naming a `prefix` path, normalized to a full path."""
    for rx in _LITERAL_RES:
        for m in rx.finditer(text):
            body = m.group(1)
            at = body.find(prefix)
            if at < 0:
                continue
            yield normalize(body[at:])


def _decorators(text: str):
    """`[(method, raw_path, body)]` for every route decorator, in file order.

    `body` runs to the next decorator, so it holds the handler source. Decorators STACKED on one function share the following
    body; a chunk with no `def` is merged forward rather than being treated as bodiless.
    """
    hits = list(_DECORATOR_RE.finditer(text))
    out = []
    for i, m in enumerate(hits):
        j = i + 1
        while True:
            end = hits[j].start() if j < len(hits) else len(text)
            chunk = text[m.end() : end]
            if re.search(r'\bdef\s', chunk) or j >= len(hits):
                break
            j += 1
        methods = [m.group(1)] if m.group(1) else re.findall(r'[\'"](\w+)[\'"]', m.group(2))
        out += [(method.upper(), m.group(3), chunk) for method in methods]
    return out


def routes(rels, prefix: str) -> set:
    """`{(METHOD, full_path)}` served by the router declared across `rels`, at `prefix`."""
    return {(m, normalize(prefix + p)) for rel in rels for m, p, _ in _decorators(_read(rel))}


def paths(rels, prefix: str) -> set:
    return {p for _, p in routes(rels, prefix)}


def ui_calls(prefix: str, ui_dirs=(UI_DIR,), bare_is_route=False) -> dict:
    """`{normalized_full_path: 'file:line'}` for every `prefix` path the UI trees reference."""
    found: dict = {}
    walks = [os.walk(os.path.join(ROOT, d)) for d in ui_dirs]
    for dirpath, dirnames, filenames in (w for walk in walks for w in walk):
        dirnames[:] = [d for d in dirnames if d not in ('node_modules', 'dist', '__tests__')]
        for name in sorted(filenames):
            if not name.endswith(('.ts', '.tsx')):
                continue
            full = os.path.join(dirpath, name)
            with open(full, encoding='utf-8', errors='replace') as fh:
                text = fh.read()
            consts = dict(_UI_CONST_RE.findall(text))
            for lineno, line in enumerate(text.splitlines(), 1):
                for var, value in consts.items():
                    line = line.replace('${%s}' % var, value)
                for path in _literals(line, prefix):
                    # The bare prefix is the `const BASE = ...` declaration itself, not a call.
                    # The backend does not serve a router's mount point as a route.
                    if path == normalize(prefix) and not bare_is_route:
                        continue
                    found.setdefault(path, f'{os.path.relpath(full, ROOT)}:{lineno}')
    return found


def _matches(path: str, known: set) -> bool:
    """`path` is served by `known` — EXACT membership after `normalize`.

    Deliberately not a wildcard match. `normalize` has already collapsed every path parameter
    to `*` on both sides (UI template hole, ninja `{p}`), so a parameter
    merely NAMED differently already compares equal and needs no fuzz. Letting a route's `*`
    additionally swallow a LITERAL call segment is pure false-negative: `/tickets/*` would
    report `/tickets/batch/` as served when the framework routes it to the `{ticket_id}`
    handler, which then fails to find a ticket called "batch". Measured 2026-08-12: zero of
    the 102 UI paths needed the fuzz, so it bought nothing
    and hid a whole class of real break — this gate exists to stop claiming coverage it does
    not have.
    """
    return path in known


def _declared(path: str) -> bool:
    return path in DECLARED_UNSERVED


def _assert_anchors() -> list:
    """Every surface's router mount is where this script believes it is."""
    problems = []
    # Quote-INSENSITIVE: `ruff format` normalises quotes, which once turned every anchor
    # into a false "the mount moved".
    unquote = lambda t: t.replace('"', "'")  # noqa: E731
    for s in SURFACES:
        for rel, literal in s.anchors:
            if unquote(literal) not in unquote(_read(rel)):
                problems.append(
                    f'{rel}: expected {literal!r} for the {s.name} surface. The mount moved — '
                    f'update SURFACES in this script, or every comparison below is fiction.'
                )
    return problems


def contract_rows() -> list:
    """`[(METHOD, full_path)]` for every endpoint row in the tables of docs/CONTRACT.md."""
    return [(m, normalize(p)) for m, p in _CONTRACT_ROW_RE.findall(_read(CONTRACT))]


def check_contract_surface() -> list:
    """Every endpoint the contract names is declared by the backend, on that method."""
    rows = contract_rows()
    if len(rows) < MIN_CONTRACT_ROWS:
        return [
            f'{CONTRACT}: parsed only {len(rows)} endpoint rows, floor is {MIN_CONTRACT_ROWS} '
            f'— the tables changed shape and this check has gone BLIND rather than green.'
        ]
    served = set()
    for s in SURFACES:
        served |= routes(s.files, s.prefix)
    return [
        f'{method} {path} is in {CONTRACT} and no backend route declares it'
        for method, path in rows
        if (method, path) not in served
    ]


def main(argv=None) -> int:
    drift = _assert_anchors()
    if drift:
        print('✗ check_api_parity.py is out of date with the code it checks:')
        for d in drift:
            print(f'    {d}')
        return 1

    failures = []
    called = set()
    for s in SURFACES:
        served = paths(s.files, s.prefix)
        calls = ui_calls(s.ui_prefix, s.ui_dirs, s.bare_is_route)
        called |= set(calls)
        print(f'[{s.name}] UI paths: {len(calls)}   backend routes: {len(served)}')

        # The gate must fail when its own eyesight fails, not report a green void.
        if len(calls) < s.min_ui_calls:
            failures.append(
                f'[{s.name}] the UI scan found only {len(calls)} paths, floor is '
                f'{s.min_ui_calls}. Either the surface really shrank — lower min_ui_calls in '
                f'SURFACES in the same diff — or the UI moved to a URL form this scan cannot '
                f'read, and this gate has gone BLIND rather than green.'
            )

        # A: every path the UI calls is served.
        for path, where in sorted(calls.items()):
            if _declared(path):
                continue
            if not _matches(path, served):
                failures.append(
                    f'[{s.name}] {path}\n        called at {where}\n'
                    f'        NOT SERVED by the backend ({s.files[0]} + route modules).'
                )

    # A declaration is a ratchet: one the UI no longer needs has to go.
    for path in sorted(set(DECLARED_UNSERVED) - called):
        failures.append(f'[declared] {path} is declared unserved, and the UI no longer calls it')

    # B: the runner/box contract.
    for problem in check_contract_surface():
        failures.append(f'[contract] {problem}')
    print(f'[contract] {len(contract_rows())} endpoint rows of {CONTRACT} checked')

    if not failures:
        print('✓ API surface: every UI path and every contract endpoint is served')
        return 0

    print(f'\n✗ {len(failures)} API surface failure(s):')
    for f in failures:
        print(f'    {f}')
    print(
        '\nFix by adding the route, or removing the caller. A path the UI names and the '
        'backend\ndeliberately does not serve goes in DECLARED_UNSERVED with a reason.'
    )
    return 1


if __name__ == '__main__':
    sys.exit(main())
