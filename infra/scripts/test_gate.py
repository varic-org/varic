#!/usr/bin/env python3
"""The unit-test gate: DISCOVER everything, tolerate only a declared list of known failures.

    infra/scripts/test_gate.py                 # run every suite
    infra/scripts/test_gate.py --suite runner  # one suite
    infra/scripts/test_gate.py --list          # what would run, and where
    infra/scripts/test_gate.py --write-known   # rewrite known_failures.txt from this run

WHY THIS EXISTS
---------------
preflight.sh names each test module on its own `run` line — 92 of them. Nothing discovers
anything, so a module that is never named is never executed, and the author has no way to
tell: the gate is green either way. On the day this script was written that was 49 of 126
local-plane modules and 55 of 70 Django modules — 79% of the cloud suite — and hiding in
them were 136 failing tests, one module that had not been importable since 2026-08-03, and
five tests that raised NameError on a missing import.

So the default is inverted. This runs EVERY test in every suite. The only thing that keeps
it green is `known_failures.txt`, which is an explicit, reviewable list, and which is
checked in BOTH directions:

  * a failure that is NOT on the list  -> RED. That is the new-breakage case.
  * an id ON the list that now passes  -> RED. The list may only ever shrink; a fixed test
    that stays quarantined is how a known-failures file rots into a second, invisible
    version of the enumeration problem this script replaces.
  * an id on the list that no longer exists -> RED, same reasoning.

WHAT THIS IS NOT
----------------
Not a replacement for preflight.sh. Preflight boots the real stack and asserts real
outcomes (which branch moved, which tickets ran) — golden journeys that cannot be
discovered. This handles the hermetic unit suites, which can.
"""

import argparse
import os
import re
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
SERVICES = os.path.join(ROOT, 'services')
KNOWN = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'known_failures.txt')

# Every hermetic suite in the repo. `kind` picks the runner; `spec` is the discovery root
# (unittest) or the app labels (django, django-sqlite). Adding a suite here is the ONLY
# bookkeeping step left — adding a test MODULE or a test METHOD requires none.
SUITES = [
    ('runner', 'unittest', 'runner', ()),
    # Missing from this table until 2026-08-26, and the omission was the silent kind: 97
    # deterministic tests ran in no gate at all — not here, not in preflight.sh, not in CI —
    # while the rulebook read as though "the *_core packages" were covered.
    ('resolver_core', 'unittest', 'resolver_core', ()),
    ('llm_core', 'unittest', 'llm_core', ()),
    # Missing until 2026-09-12: the shared credential brain both planes import had six
    # hermetic modules that no gate ran (bughunter, owned-MCP-client PR-1 review).
    ('credentials_core', 'unittest', 'credentials_core', ()),
    # The process helpers the desktop server, the worker and the runner are started through.
    ('proc_core', 'unittest', 'proc_core', ()),
    # The connectors both planes run — one file per database engine and per MCP preset,
    # the catalog, and the executor. `database/test_live_postgres` boots a REAL Postgres
    # (or takes the CI one from POSTGRES_HOST/PORT) and `database/test_live_mysql` needs
    # the compose MySQL (or MYSQL_HOST/PORT); both are preflight's by name, like the
    # browser gates above. The fake-driver, node, registry, catalog and purity suites are
    # hermetic. Nested packages: `_modules` walks them.
    ('integrations', 'unittest', 'integrations', ('test_live_postgres', 'test_live_mysql')),
    ('lessons_core', 'unittest', 'lessons_core', ()),
    # The fence parsers against the corpus the client shares (services/plans_core/fence_corpus.json).
    ('plans_core', 'unittest', 'plans_core', ()),
    ('knowledge_core', 'unittest', 'knowledge_core', ()),
    ('setup_core', 'unittest', 'setup_core', ()),
    # The shared setup engine and the worker-box daemon. Both are plain unittest packages
    # with no Django and no broker, so this gate can run them exactly as it runs runner/.
    ('setup_engine', 'unittest', 'setup_engine', ()),
    ('host_agent', 'unittest', 'host_agent', ()),
    # The render sidecar (services/renderer): its server against a fake render function,
    # the wall against a sleeping child. The one real-Chromium case skips itself where
    # Playwright is absent, so this costs the gate a few seconds.
    ('renderer', 'unittest', 'renderer', ()),
    # `infra/scripts/tests`, not `infra/scripts`: the tests moved into their own folder
    # like everywhere else, but that folder is deliberately NOT a package — its parent
    # isn't one either — so discovery still imports these as top-level modules and their
    # ids are unchanged. test_gate.py itself stays beside them: it is this runner, not a
    # test, and gate_audit.py imports it by name.
    ('infra', 'unittest-root', 'infra/scripts/tests', ()),
    # The real-stack journeys (infra/scripts/journeys) belong to preflight.sh, which builds
    # apps/frontend/dist and installs chromium first. They are not a suite here, so a module
    # added there is gated only once preflight names it.
    ('django', 'django', 'devtools agentbuilder opsconsole core', ()),
    # The same backend on its DESKTOP profile (config.settings_desktop, one SQLite file):
    # every migration from zero, then the tests tagged `desktop`. Starts with no entry in
    # known_failures.txt and must stay that way — the ids are the Postgres row's ids, so a
    # line added for this row would also excuse the test on Postgres.
    ('django-sqlite', 'django-sqlite', 'devtools agentbuilder opsconsole core', ()),
]

_DJANGO_SCRIPT = {'django': 'backend_tests.sh', 'django-sqlite': 'backend_tests_sqlite.sh'}

# Suites run side by side, longest first, so the short ones fill in behind the two Django
# lanes instead of queueing after them (serial was ~22 min on the CI box). Only the Postgres
# lane gets Django's --parallel: the SQLite lane's test database is a WAL file and Django
# clones it with a plain file copy, which can miss the WAL's uncheckpointed tail.
_JOBS = int(os.environ.get('TEST_GATE_JOBS') or 3)
_DJANGO_PARALLEL = os.environ.get('DJANGO_TEST_PARALLEL') or str(min(os.cpu_count() or 1, 3))
_LONGEST_FIRST = ('django', 'django-sqlite', 'infra', 'setup_engine')

# `FAIL: name (full.dotted.id)` / `ERROR: name (full.dotted.id)`. The parenthesised value is
# the id unittest itself would accept back on the command line, which is what makes an entry
# in known_failures.txt directly re-runnable by a human.
_RESULT = re.compile(r'^(?:FAIL|ERROR): \S+ \((.+?)\)\s*$', re.M)
_COUNT = re.compile(r'^Ran (\d+) tests?', re.M)
# Cap per-suite output so one pathological suite cannot bury the summary.
_MAX_LOG = 60_000


def _python():
    """A python with the backend deps — same resolution order preflight.sh uses."""
    for cand in (
        os.environ.get('PREFLIGHT_PY'),
        os.path.join(os.environ.get('HOME', ''), '.varic-venv', 'bin', 'python'),
        os.path.join(ROOT, '.venv', 'bin', 'python'),
        'python3',
    ):
        if not cand:
            continue
        try:
            subprocess.run(
                [cand, '-c', 'import django,gunicorn,httpx,requests'],
                check=True,
                capture_output=True,
            )
            return cand
        except (OSError, subprocess.CalledProcessError):
            continue
    sys.exit('test_gate: no python with the backend deps (set PREFLIGHT_PY)')


def _modules(spec, skip):
    """Dotted module names under `spec`, minus `skip`. Used instead of `discover` when a
    suite has exclusions, since unittest discovery has no exclude switch. Walks subpackages
    (`integrations/database/`) the way `discover` would, so a nested module is run and its
    `skip` entry — a bare module name — is honoured wherever it sits."""
    root = os.path.join(SERVICES, spec)
    out = []
    for d, subdirs, files in os.walk(root):
        subdirs[:] = sorted(s for s in subdirs if os.path.isfile(os.path.join(d, s, '__init__.py')))
        pkg = os.path.relpath(d, SERVICES).replace(os.sep, '.')
        for f in sorted(files):
            if f.startswith('test_') and f.endswith('.py') and f[:-3] not in skip:
                out.append(f'{pkg}.{f[:-3]}')
    return out


def _run(suite, kind, spec, skip, py):
    """Run one suite. Returns (failed_ids, tests_run, raw_output, seconds)."""
    start = time.monotonic()
    if kind in _DJANGO_SCRIPT:
        cmd = ['bash', os.path.join(ROOT, 'infra', 'scripts', _DJANGO_SCRIPT[kind]), *spec.split()]
        env = {**os.environ, 'BACKEND_PY': py}
        if kind == 'django':
            env['DJANGO_TEST_PARALLEL'] = _DJANGO_PARALLEL
        cwd = ROOT
    elif kind == 'unittest-root':
        cmd = [py, '-m', 'unittest', 'discover', '-s', spec, '-p', 'test_*.py']
        env = os.environ.copy()
        cwd = ROOT
    elif skip:
        cmd = [py, '-m', 'unittest', *_modules(spec, skip)]
        env = {**os.environ, 'PYTHONPATH': SERVICES}
        cwd = SERVICES
    else:
        cmd = [py, '-m', 'unittest', 'discover', '-s', spec, '-t', '.', '-p', 'test_*.py']
        env = {**os.environ, 'PYTHONPATH': SERVICES}
        cwd = SERVICES

    proc = subprocess.run(cmd, cwd=cwd, env=env, capture_output=True, text=True)
    out = proc.stdout + proc.stderr
    ran = sum(int(m) for m in _COUNT.findall(out))
    secs = time.monotonic() - start
    # A suite that crashed before running anything is a hard failure, not "0 failures".
    if ran == 0 and proc.returncode != 0:
        return ({f'{suite}::SUITE-DID-NOT-RUN'}, 0, out, secs)
    return (set(_RESULT.findall(out)), ran, out, secs)


def _read_known():
    if not os.path.exists(KNOWN):
        return set()
    ids = set()
    for line in open(KNOWN):
        line = line.split('#', 1)[0].strip()
        if line:
            ids.add(line)
    return ids


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument('--suite', action='append', help='run only these suites (repeatable)')
    ap.add_argument('--list', action='store_true', help='print the suite table and exit')
    ap.add_argument('--write-known', action='store_true', help='rewrite known_failures.txt')
    args = ap.parse_args()

    suites = [s for s in SUITES if not args.suite or s[0] in args.suite]
    if args.list:
        for name, kind, spec, skip in suites:
            extra = f'   (preflight owns: {", ".join(skip)})' if skip else ''
            print(f'  {name:<18} {kind:<14} {spec}{extra}')
        return 0

    py = _python()
    print(
        f'test_gate: python => {py}  ({_JOBS} suites at a time, django --parallel {_DJANGO_PARALLEL})'
    )
    rank = {name: i for i, name in enumerate(_LONGEST_FIRST)}
    order = sorted(suites, key=lambda s: rank.get(s[0], len(rank)))
    failed, total, outputs, by_suite = set(), 0, {}, {}
    with ThreadPoolExecutor(max_workers=_JOBS) as pool:
        futures = {s[0]: pool.submit(_run, *s, py) for s in order}
        # Reported in SUITES order whatever order they finish in, so two runs read alike.
        for name, *_ in suites:
            ids, ran, out, secs = futures[name].result()
            total += ran
            failed |= ids
            outputs[name], by_suite[name] = out, ids
            mark = '✓' if not ids else '✗'
            print(
                f'{mark} {name:<18} {ran:>5} tests, {len(ids):>3} failing  {secs:>5.0f}s',
                flush=True,
            )

    if args.write_known:
        with open(KNOWN, 'w') as f:
            f.write(_HEADER)
            for i in sorted(failed):
                f.write(i + '\n')
        print(f'\ntest_gate: wrote {len(failed)} ids to {os.path.relpath(KNOWN, ROOT)}')
        return 0

    known = _read_known()
    new = sorted(failed - known)
    # The shrink-check only makes sense over a FULL run. With --suite, every known id
    # belonging to a suite that did not run looks "fixed", which is noise, not a finding.
    partial = bool(args.suite)
    fixed = [] if partial else sorted(known - failed)

    print(f'\ntest_gate: {total} tests, {len(failed)} failing, {len(known)} known')
    if partial:
        print('  (partial run — the known_failures shrink-check needs every suite)')
    if new:
        print(f'\n✗ {len(new)} FAILURE(S) NOT IN known_failures.txt — this is new breakage:')
        for i in new:
            print(f'    {i}')
        # Print the actual tracebacks. Without this the gate reports ids and nothing else,
        # which is useless from a CI log where you cannot re-run the suite by hand — and
        # the environment that produced the failure is exactly the one you cannot reach.
        for name in sorted({s for s in by_suite if by_suite[s] & set(new)}):
            body = outputs[name]
            print(f'\n{"─" * 78}\n── output: {name}\n{"─" * 78}')
            print(body if len(body) <= _MAX_LOG else body[-_MAX_LOG:])
    if fixed:
        print(f'\n✗ {len(fixed)} id(s) in known_failures.txt no longer fail (or no longer exist).')
        print('  Delete them — the list may only shrink:')
        for i in fixed:
            print(f'    {i}')
    if new or fixed:
        print('\n  Full output of a single suite:  infra/scripts/test_gate.py --suite <name>')
        return 1
    print('✓ every discovered test either passes or is a declared known failure')
    return 0


_HEADER = """# Known failures — the ONLY thing keeping infra/scripts/test_gate.py green.
#
# One test id per line, as unittest prints it, so each is directly re-runnable:
#     cd services && PYTHONPATH=. python -m unittest <id>
#     infra/scripts/backend_tests.sh <id>          # for devtools/agentbuilder/opsconsole
#
# THIS LIST MAY ONLY SHRINK. The gate fails if an id here starts passing or stops
# existing, so a fix cannot be silently absorbed and a deleted test cannot leave a
# stale entry behind. Adding a line is a deliberate, reviewable act.
#
# Do not add a line to make a red build green. Add one only when the failure is
# understood, recorded below, and someone owns it.
"""


if __name__ == '__main__':
    sys.exit(main())
