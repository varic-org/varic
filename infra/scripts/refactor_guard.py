#!/usr/bin/env python3
"""Prove a file split moved code without changing it.

A split is only safe if every definition survived and none of their bodies drifted.
Eyeballing a 400-file diff cannot establish that; parsing it can. Twelve refactor PRs
(#459-#470) were verified this way with a throwaway script that was never committed —
so the method lived in one person's terminal history instead of in the repo. This is
that method, committed.

    # before touching anything
    infra/scripts/refactor_guard.py capture --out /tmp/sig.json services/orchestrator/chat.py

    # after the split, against every file the code could have landed in
    infra/scripts/refactor_guard.py verify --sig /tmp/sig.json services/orchestrator/

Comparison is STRUCTURAL, never textual: each definition is keyed by qualified name and
hashed from `ast.dump(node)` with positions excluded, so moving a function between files,
reindenting it, or reordering the file changes nothing. Editing a body changes the hash.

What it reports, and why each one has bitten this repo:

  MISSING    a definition that existed before and is now nowhere. The core proof.
  CHANGED    a body that differs. A split must not edit; if it did, that is a
             behaviour change hiding inside a "code moved" diff.
  DUPLICATED one name now defined in two modules. Regex-splitting devtoolsService.ts
             produced 69 exported types from an original 66 — three silent copies.
             Set-comparison alone would have called that a pass.
  UNBOUND    a name other modules import from the original module that no longer
             resolves there. ruff F401 strips a re-export the moment its last direct
             caller moves out, and tests reaching it THROUGH the module then break.

LIMITATION worth knowing before you trust a green run: matching is GLOBAL across the
verified tree, by name and hash. It has to be — the whole point of a split is that
definitions move. But that means a definition deleted from one module is reported as
surviving if a BYTE-IDENTICAL copy exists in an unrelated file. Real case: splitting
`test_browser_plan_mode.py` dropped its `tearDownModule`, and `test_browser_streams.py`
happens to carry the identical boilerplate, so the census said nothing. For test-module
splits the authoritative proof is the test-ID census (unittest's own loader, before and
after), not this tool.

Decorators are part of the node, deliberately: `ast.ClassDef.lineno` points at `class`,
not at the decorator above it, and an earlier line-span extraction dropped 16 of 20
`@override_settings` and broke 13 tests.
"""

from __future__ import annotations

import argparse
import ast
import copy
import hashlib
import json
import sys
from pathlib import Path

SKIP_DIRS = {
    '.git',
    'node_modules',
    '.venv',
    'venv',
    '__pycache__',
    'dist',
    'build',
    '.claude',
    'graphify-out',
    'migrations',
    'fixtures',
}


def _py_files(paths: list[str]) -> list[Path]:
    """Every .py file under the given files/dirs, minus the vendored and generated."""
    out: list[Path] = []
    for raw in paths:
        p = Path(raw)
        if p.is_file() and p.suffix == '.py':
            out.append(p)
        elif p.is_dir():
            for f in p.rglob('*.py'):
                if not any(part in SKIP_DIRS for part in f.parts):
                    out.append(f)
    return sorted(set(out))


def _hash(node: ast.AST) -> str:
    """Position-independent fingerprint of a definition.

    `ast.dump` without attributes omits lineno/col_offset, so relocation and
    reformatting are invisible while any change to the code itself is not.
    """
    return hashlib.sha256(ast.dump(node).encode()).hexdigest()[:16]


def _body_hash(node: ast.AST) -> str:
    """The same fingerprint with decorators stripped.

    Splitting a route surface legitimately rewrites `@app.post` to `@router.post`
    on every handler; reporting 81 such handlers as "body changed" buries the one
    that really was edited. Comparing both hashes separates a rewired decorator
    from altered code — and still catches a decorator that went MISSING, which is
    the failure that once dropped 16 of 20 `@override_settings`.
    """
    if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
        return _hash(node)
    clone = copy.deepcopy(node)
    clone.decorator_list = []
    return hashlib.sha256(ast.dump(clone).encode()).hexdigest()[:16]


class _Unqualify(ast.NodeTransformer):
    """Rewrite `ns.name` back to `name` for the given namespace prefixes.

    This repo's split pattern rewires call sites through a late-bound view — a
    handler that called `_proxy_response(...)` calls `web._proxy_response(...)`
    once it lives in a sibling. That is a REAL edit to the body and an AST diff is
    right to see it, but it is also the mechanically-applied consequence of the
    move rather than a change in behaviour. Normalising it out separates "this
    function was rewired" (expected, 111 of 151 in the web.py split) from "someone
    edited this function while moving it" (the thing worth blocking a merge over).
    """

    def __init__(self, prefixes: set[str]):
        self.prefixes = prefixes

    def visit_Attribute(self, node: ast.Attribute):
        self.generic_visit(node)
        if isinstance(node.value, ast.Name) and node.value.id in self.prefixes:
            return ast.Name(id=node.attr, ctx=node.ctx)
        return node


def _norm_hash(node: ast.AST, prefixes: set[str]) -> str:
    """Fingerprint with namespace qualification normalised away."""
    if not prefixes:
        return _hash(node)
    clone = _Unqualify(prefixes).visit(copy.deepcopy(node))
    return hashlib.sha256(ast.dump(clone).encode()).hexdigest()[:16]


def _defs(tree: ast.Module) -> dict[str, ast.AST]:
    """Top-level defs/classes, plus one level of methods (`Class.method`).

    One level, not full recursion: nested closures move with their parent by
    definition, so hashing them separately would report the same change twice.
    """
    found: dict[str, ast.AST] = {}
    for node in tree.body:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            found[node.name] = node
            if isinstance(node, ast.ClassDef):
                for sub in node.body:
                    if isinstance(sub, (ast.FunctionDef, ast.AsyncFunctionDef)):
                        found[f'{node.name}.{sub.name}'] = sub
    return found


def _module_level_names(tree: ast.Module) -> set[str]:
    """Everything a module binds at import time — defs, classes, assignments AND
    imports. The last word is the one that costs: #470 qualified only the names its
    module defined, so siblings imported a helper straight from its source and the
    tests' patch on the parent went unseen. 40 tests failed, saying nothing useful."""
    names: set[str] = set()
    for node in tree.body:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            names.add(node.name)
        elif isinstance(node, ast.Assign):
            for t in node.targets:
                if isinstance(t, ast.Name):
                    names.add(t.id)
        elif isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name):
            names.add(node.target.id)
        elif isinstance(node, (ast.Import, ast.ImportFrom)):
            for a in node.names:
                names.add(a.asname or a.name.split('.')[0])
    return names


def _ns_prefixes(path: Path, tree: ast.Module) -> set[str]:
    """Namespace names a split may legitimately route call sites through: the
    original module's own stem (`web`), plus any late-bound view it imports
    (`preview_ns`/`boot_ns`/`sdk_ns`/`verify_ns`/`rb_ns` export `preview`, `boot`,
    `sdk`, `verify`, `rb`)."""
    names = {path.stem}
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom) and (node.module or '').endswith('_ns'):
            names.update(a.asname or a.name for a in node.names)
        elif isinstance(node, ast.Import):
            for a in node.names:
                if a.name.endswith('_ns'):
                    names.add(a.asname or a.name.split('.')[-1])
    return names


def _parse(path: Path) -> ast.Module | None:
    try:
        return ast.parse(path.read_text(encoding='utf-8'), filename=str(path))
    except (SyntaxError, UnicodeDecodeError) as exc:
        print(f'  ! unparseable, skipped: {path} ({exc})', file=sys.stderr)
        return None


def capture(paths: list[str], out: str, root: str) -> int:
    # Relative paths are read UNDER root: capturing a past tree (a worktree of main) with
    # repo-relative paths once read the working copy instead, so the split was compared
    # with itself and every body change passed.
    files = _py_files([str(Path(root, p)) for p in paths])
    if not files:
        print('nothing to capture — no .py files matched', file=sys.stderr)
        return 2
    defs: dict[str, dict] = {}
    bound: dict[str, list[str]] = {}
    for f in files:
        tree = _parse(f)
        if tree is None:
            continue
        rel = str(f)
        bound[rel] = sorted(_module_level_names(tree))
        prefixes = _ns_prefixes(f, tree)
        for name, node in _defs(tree).items():
            defs.setdefault(
                name,
                {
                    'hash': _hash(node),
                    'body': _body_hash(node),
                    'norm': _norm_hash(node, prefixes),
                    'files': [],
                },
            )['files'].append(rel)
    sig = {'root': root, 'files': [str(f) for f in files], 'defs': defs, 'bound': bound}
    Path(out).write_text(json.dumps(sig, indent=1))
    print(f'captured {len(defs)} definitions from {len(files)} file(s) -> {out}')
    return 0


def _module_aliases(tree: ast.Module, module_stem: str) -> set[str]:
    """Every local name that refers to the captured module in this file.

    `import preview_engine as eng` is idiomatic here, and a scanner matching only
    the literal module name sees none of the `eng.route_enum` reads that follow.
    That is not hypothetical: `route_enum` lost its binding in the preview_engine
    split, UNBOUND reported nothing, and the resolver-purity test errored in CI
    instead — the exact failure this check exists to catch, one alias away.
    """
    aliases = {module_stem}
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for a in node.names:
                if a.name.split('.')[-1] == module_stem and a.asname:
                    aliases.add(a.asname)
        elif isinstance(node, ast.ImportFrom):
            for a in node.names:
                if a.name == module_stem and a.asname:
                    aliases.add(a.asname)
    return aliases


def _reachable_names(paths: list[str], module_stem: str) -> set[str]:
    """Names other modules import FROM the captured module, by any route —
    `from .x import a, b`, `import x as y` then `y.a`, or a patch target string."""
    wanted: set[str] = set()
    for f in _py_files(paths):
        tree = _parse(f)
        if tree is None:
            continue
        aliases = _module_aliases(tree, module_stem)
        for node in ast.walk(tree):
            if isinstance(node, ast.ImportFrom) and node.module:
                if node.module.split('.')[-1] == module_stem:
                    wanted.update(a.name for a in node.names)
            elif isinstance(node, ast.Attribute) and isinstance(node.value, ast.Name):
                if node.value.id in aliases:
                    wanted.add(node.attr)
            elif isinstance(node, ast.Constant) and isinstance(node.value, str):
                # patch('pkg.module.name') — the string form no grep of imports finds
                bits = node.value.split('.')
                if len(bits) >= 2 and module_stem in bits[:-1]:
                    wanted.add(bits[-1])
    return wanted


def _flatten(defs: dict[str, dict], key: str = 'hash') -> dict[str, dict]:
    """Re-key definitions by BARE name, dropping the owning class.

    Splitting a test module moves methods from one TestCase into several topic
    subclasses, so `RulebookTestCase.test_x` becomes `RulebookLifecycleTest.test_x`.
    Class-qualified keys call all 31 of those MISSING, which is true of the name and
    false of the code. In flat mode the method is the unit — the same census unittest
    itself performs when it discovers tests.
    """
    out: dict[str, dict] = {}
    for name, rec in defs.items():
        bare = name.rsplit('.', 1)[-1]
        slot = out.setdefault(bare, {'files': [], 'hashes': [], 'bodies': [], 'norms': []})
        for src, dst in (
            ('files', 'files'),
            ('hashes', 'hashes'),
            ('bodies', 'bodies'),
            ('norms', 'norms'),
        ):
            got = rec.get(src)
            if isinstance(got, list):
                slot[dst].extend(got)
        for single, dst in (('hash', 'hashes'), ('body', 'bodies'), ('norm', 'norms')):
            if single in rec:
                slot[dst].append(rec[single])
    return out


def verify(
    sig_path: str,
    paths: list[str],
    scope: list[str] | None,
    flat: bool = False,
    ns: list[str] | None = None,
) -> int:
    sig = json.loads(Path(sig_path).read_text())
    old_defs: dict[str, dict] = sig['defs']

    # The namespace a split routes through is named after the ORIGINAL module, so
    # the captured stems must travel with the signature — a sibling called
    # `web_projects.py` reaches its parent as `web.`, never as `web_projects.`.
    # The prefix set MUST be identical on both sides. An earlier version added every
    # sibling stem in the verify directory (317 of them for one orchestrator split)
    # while the capture side knew only its own stem — so an untouched `streams.foo()`
    # was stripped after and not before, and five identical functions were reported
    # as edited. Symmetry is the whole property that makes this comparison mean
    # anything. Extra namespaces are opt-in, via --ns, and apply to both sides.
    captured_stems = {Path(f).stem for f in sig['files']} | set(ns or [])

    now: dict[str, dict] = {}
    for f in _py_files(paths):
        tree = _parse(f)
        if tree is None:
            continue
        prefixes = _ns_prefixes(f, tree) | captured_stems
        for name, node in _defs(tree).items():
            slot = now.setdefault(name, {'files': [], 'hashes': [], 'bodies': [], 'norms': []})
            slot['files'].append(str(f))
            slot['hashes'].append(_hash(node))
            slot['bodies'].append(_body_hash(node))
            slot['norms'].append(_norm_hash(node, prefixes))

    # Match on HASH, not on name. A name alone is far too coarse across a real tree:
    # `create_ticket` is legitimately both the domain function in queue.py and the
    # route handler in web_tickets.py. Validating this tool against the landed
    # web.py split reported 25 such collisions as duplicates — all of them ordinary
    # Python. What actually threatens a split is the SAME definition existing twice.
    if flat:
        # Compare method-to-method, ignoring which class now owns each one.
        now = _flatten(now)
        old_defs = {
            k.rsplit('.', 1)[-1]: v
            for k, v in sorted(old_defs.items(), key=lambda kv: kv[0].count('.'))
        }

    missing, changed, decorated, requalified, duplicated = [], [], [], [], {}
    for name, old in old_defs.items():
        hits = now.get(name)
        if hits is None:
            missing.append(name)
            continue
        pairs = list(zip(hits['files'], hits['hashes'], hits['bodies'], hits['norms'], strict=True))
        exact = [f for f, h, _b, _n in pairs if h == old['hash']]
        if exact:
            if len(exact) > 1:
                duplicated[name] = exact
            continue
        if any(n == old.get('norm') for _f, _h, _b, n in pairs):
            requalified.append(name)
            continue
        same_body = [f for f, _h, b, _n in pairs if b == old.get('body')]
        (decorated if same_body else changed).append(name)

    unbound: dict[str, list[str]] = {}
    if scope:
        # Resolve the module by STEM inside the tree being verified, never by the
        # path it was captured from. Captures are normally taken from a temp copy
        # (`git show main:path > /tmp/orig.py`), and reading that path back compares
        # the original against ITSELF — so this whole check silently passed on every
        # split it was run against, which is the worst way for a check to be wrong.
        by_stem = {p.stem: p for p in _py_files(paths)}
        for original in sig['files']:
            stem = Path(original).stem
            current = by_stem.get(stem)
            if current is None:
                continue  # the module is gone entirely; MISSING covers that
            tree = _parse(current)
            if tree is None:
                continue
            bound_now = _module_level_names(tree)
            wanted = _reachable_names(scope, stem)
            gone = sorted(
                w for w in wanted if w in set(sig['bound'].get(original, [])) and w not in bound_now
            )
            if gone:
                unbound[original] = gone

    print(f'definitions: {len(old_defs)} captured, {len(now)} found now')
    ok = True
    for label, items in (
        ('MISSING (definition no longer exists anywhere)', missing),
        ('CHANGED (body differs — a split must not edit)', changed),
        (
            'DECORATORS differ (body identical — expected only when rewiring a '
            'route surface; otherwise a decorator was dropped)',
            decorated,
        ),
    ):
        if items:
            ok = False
            print(f'\n✗ {label}: {len(items)}')
            for n in sorted(items)[:40]:
                print(f'    {n}')
            if len(items) > 40:
                print(f'    ... and {len(items) - 40} more')
    if duplicated:
        ok = False
        print(f'\n✗ DUPLICATED (the same definition in two modules): {len(duplicated)}')
        for n, files in sorted(duplicated.items())[:40]:
            print(f'    {n}: {", ".join(files)}')
    if unbound:
        ok = False
        print('\n✗ UNBOUND (reached through the module, no longer bound on it):')
        for mod, names in sorted(unbound.items()):
            print(f'    {mod}: {", ".join(names)}')
        print(
            '    -> restore as re-exports with `# noqa: F401`, or route callers through the _ns view'
        )
    if requalified:
        print(
            f'\n· REQUALIFIED (routed through a namespace view, otherwise identical): '
            f'{len(requalified)}'
        )
    if ok:
        print('\n✓ every definition survived, no body changed, nothing duplicated')
    return 0 if ok else 1


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    sub = ap.add_subparsers(dest='cmd', required=True)

    c = sub.add_parser('capture', help='fingerprint definitions BEFORE a split')
    c.add_argument('paths', nargs='+')
    c.add_argument('--out', required=True)
    c.add_argument(
        '--root',
        default='.',
        help='tree the relative paths are read from, e.g. a `git worktree` of the base branch',
    )

    v = sub.add_parser('verify', help='check a post-split tree against a capture')
    v.add_argument('paths', nargs='+')
    v.add_argument('--sig', required=True)
    v.add_argument(
        '--ns',
        nargs='*',
        help='extra namespace names moved code may route through, beyond the original '
        'module stem (e.g. a second sibling the split created). Applied to BOTH sides.',
    )
    v.add_argument(
        '--flat',
        action='store_true',
        help='key methods by bare name, ignoring the owning class (test-module splits)',
    )
    v.add_argument(
        '--scope',
        nargs='*',
        help='trees to search for names reached THROUGH the split module (enables UNBOUND)',
    )

    args = ap.parse_args(argv)
    if args.cmd == 'capture':
        return capture(args.paths, args.out, args.root)
    return verify(args.sig, args.paths, args.scope, args.flat, args.ns)


if __name__ == '__main__':
    raise SystemExit(main())
