"""Inside a clean box: does the installed code import everything it will ever reach for?

Run by `box_bundle_smoke.sh` inside a bare ubuntu:22.04 after the bundle was installed the way
`install_host_agent.sh` installs it -- no checkout, no PYTHONPATH beyond what the installed
wrapper sets. Two checks per installed package, both of which the 2026-09-27 real-box e2e
needed (setup died on `from integrations.database import chat_tool`, a top-level import
three packages away from anything the bundle listed):

  1. IMPORT every module. A missing top-level import fails here, on the box's own python.
  2. RESOLVE every `import` statement in the source, the ones inside functions included, whose
     top-level name is one of this repo's packages OR a third-party distribution (anything
     that is not the standard library). A lazy import runs only on the path that needs it --
     often the path a person is waiting on -- so it is checked by name, not run. The runner's
     venv held `requests` alone while llm_core reaches for httpx inside a function: the first
     self-hosted rulebook scan died in "No module named 'httpx'" (2026-11-30) with this check
     green, because it only resolved the repo's own names. A line marked `HOST HOOK` is a
     seam the host plane fills (the orchestrator) and is the one declared exception.

    python box_bundle_check.py agent  <repo-packages,csv>
    python box_bundle_check.py runner <repo-packages,csv> <runner-src/services>
"""

from __future__ import annotations

import ast
import importlib
import importlib.metadata
import importlib.util
import os
import sys
import traceback

# The interpreter's own modules: the only imports that need no distribution installed.
STDLIB = frozenset(sys.stdlib_module_names) | {'__future__'}


def _files(root: str):
    for dp, dn, fn in os.walk(root):
        dn[:] = [d for d in dn if d not in ('tests', '__pycache__')]
        # main.py first: runner's siblings bind `sys.modules['runner.main']` at import.
        for f in sorted(fn, key=lambda f: (f != 'main.py', f)):
            if f.endswith('.py') and not f.startswith('test_'):
                yield os.path.join(dp, f)


def _module(path: str, base: str) -> str:
    rel = os.path.relpath(path, base)[:-3].replace(os.sep, '.')
    return rel.removesuffix('.__init__')


def check(packages, repo_pkgs, base_of) -> list:
    failures = []
    for pkg in packages:
        base = base_of(pkg)
        for path in _files(os.path.join(base, pkg)):
            name = _module(path, base)
            try:
                importlib.import_module(name)
            except BaseException:  # noqa: BLE001 -- SystemExit at import is a failure too
                failures.append(f'import {name}: {traceback.format_exc().strip().splitlines()[-1]}')
            src = open(path, encoding='utf-8').read()
            lines = src.splitlines()
            try:
                tree = ast.parse(src)
            except SyntaxError as exc:
                failures.append(f'{name}:{exc.lineno} does not parse on this python: {exc.msg}')
                continue
            for node in ast.walk(tree):
                if isinstance(node, ast.Import):
                    mods = [a.name for a in node.names]
                elif isinstance(node, ast.ImportFrom) and node.level == 0 and node.module:
                    mods = [node.module]
                else:
                    continue
                for mod in mods:
                    top = mod.split('.')[0]
                    span = '\n'.join(lines[node.lineno - 1 : node.end_lineno])
                    if top in STDLIB or 'HOST HOOK' in span:
                        continue
                    if importlib.util.find_spec(top) is None:
                        what = 'repo package' if top in repo_pkgs else 'third-party'
                        failures.append(
                            f'{name}:{node.lineno} imports {mod}, not installed ({what})'
                        )
    return failures


def main(argv) -> int:
    role, repo_pkgs = argv[1], set(argv[2].split(','))
    if role == 'agent':
        dist = importlib.metadata.distribution('varic-host-agent')
        packages = sorted({str(f).split('/')[0] for f in dist.files if str(f).endswith('.py')})
        packages = [p for p in packages if p in repo_pkgs]
        failures = check(packages, repo_pkgs, lambda p: str(dist.locate_file('')))
    else:
        src = argv[3]
        packages = sorted(d for d in os.listdir(src) if os.path.isdir(os.path.join(src, d)))
        failures = check(packages, repo_pkgs, lambda p: src)
    print(f'{role}: {len(packages)} packages checked: {", ".join(packages)}')
    for f in failures:
        print(f'  FAIL {f}')
    return 1 if failures else 0


if __name__ == '__main__':
    sys.exit(main(sys.argv))
