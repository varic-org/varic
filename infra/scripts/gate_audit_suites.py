"""Which test files the suites preflight runs whole cover: an npm workspace's `npm test`, and the
e2e tests' `--grep @smoke`. Both read what the command really selects, never a file's name alone."""

import fnmatch
import json
import os
import re

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..', '..'))
_DESCRIBE_RE = re.compile(r'^[ \t]*test\.describe\(.*$', re.M)


def npm_test_covers(preflight_src, relpath):
    """Does preflight run this file via an `npm test` it invokes in some workspace directory?

    Preflight does not name desktop test files; it runs the SUITE:

        run "desktop suite …" bash -c "cd '$ROOT/apps/desktop' && npm test"

    and `apps/desktop/package.json` declares `"test": "node --test test/*.test.js"`. So
    `ota.test.js` is genuinely executed by the gate while appearing nowhere in preflight.sh.
    Reporting that as "preflight never runs it" is not a conservative default — it made a real
    gate read as absent, and `--strict` then punished the human who blessed the shard.

    Deliberately narrow: resolve `cd <dir> && npm test` to that directory's `scripts.test`, and
    match the file against the GLOBS that script actually names. A suite that stops covering the
    file (someone narrows the glob) stops satisfying this, which is the property that matters.
    """
    for raw_dir in re.findall(
        r"cd\s+'?([^'\"\s&]+)'?\s*&&\s*npm\s+(?:run\s+)?test\b", preflight_src
    ):
        pkg_dir = raw_dir.replace('$ROOT', ROOT).replace('${ROOT}', ROOT)
        if not os.path.isabs(pkg_dir):
            pkg_dir = os.path.join(ROOT, pkg_dir)
        pkg = os.path.join(pkg_dir, 'package.json')
        if not os.path.exists(pkg):
            continue
        try:
            with open(pkg) as f:
                script = (json.load(f).get('scripts') or {}).get('test') or ''
        except (OSError, ValueError):
            continue
        try:
            rel_to_pkg = os.path.relpath(os.path.join(ROOT, relpath), pkg_dir)
        except ValueError:
            continue
        if rel_to_pkg.startswith(os.pardir):
            continue  # the file is not under this package at all
        for token in script.split():
            if ('*' in token or '?' in token) and fnmatch.fnmatch(rel_to_pkg, token):
                return True
            if token == rel_to_pkg:
                return True
    return False


def e2e_smoke_covers(preflight_src, relpath):
    """Does preflight's `--grep @smoke` run execute every test in this e2e spec?

    Every one: the link names a whole file, so one test left out of the smoke run would be a part
    of the requirement nothing checks."""
    if not re.fullmatch(r'e2e/specs/[^/]+\.spec\.ts', relpath):
        return False
    commands = '\n'.join(ln for ln in preflight_src.splitlines() if not ln.lstrip().startswith('#'))
    if not re.search(r'e2e/playwright\.config\.ts"?\s+--grep @smoke\b', commands):
        return False
    with open(os.path.join(ROOT, relpath)) as f:
        tests = re.split(r'^[ \t]*test(?:\.\w+)?\(', _DESCRIBE_RE.sub('', f.read()), flags=re.M)[1:]
    return bool(tests) and all(re.search(r"tag:[^\n]*'@smoke'", t) for t in tests)
