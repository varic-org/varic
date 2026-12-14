#!/usr/bin/env python3
"""gate_audit.py — cross-check the requirement registry against the real tests.

The registry (docs/requirements/*.md) is the ORACLE: the human-blessed list of what must be true
about this repo. This script does NOT run the tests — preflight does that. It checks the
*bookkeeping* that keeps the gate honest as the product evolves:

  - every BLESSED requirement links to a test that actually exists, is not skipped,
    AND is executed by preflight                                        -> else it's UNGATED
  - every journey test maps back to a requirement                       -> else it's an ORPHAN
  - ids are unique, statuses are valid, and the generated files are not stale

"Gated" is a strong claim: the linked test method must be defined (a real `def`, not a mention in
a comment), in the named class, not `@skip`-ed, in a file preflight actually runs. Anything less
counts as UNGATED with a reason.

It regenerates two files from the shards (never hand-edit them):
  - docs/requirements/INDEX.md   the scannable table
  - docs/GATE_GAPS.md            the nag-list (ungated blessed reqs, orphan tests, proposed reqs)
In --check mode it writes nothing, but it DOES verify the two files match what the shards say —
a stale index is reported (and fails --strict), so shard edits can't silently outrun the ledger.

Strictness (the teeth):
  - An ungated blessed requirement fails --strict UNLESS its shard carries a human-blessed
    `gap_accepted:` line (a dated reason the gap is tolerated, e.g. "needs LLM stub"). That is a
    RATCHET: known gaps are frozen where a human signed off; any NEW gap blocks.
  - Orphan tests, duplicate ids, unknown statuses, and stale generated files always fail --strict.

  gate_audit.py            regenerate INDEX.md + GATE_GAPS.md, print summary   (dev / /gate-check)
  gate_audit.py --check    verify + print only, write nothing                  (preflight / CI)
  gate_audit.py --strict   exit 1 on any unaccepted gap / orphan / bookkeeping issue

Zero dependencies (stdlib only). Run from anywhere:  python infra/scripts/gate_audit.py
"""

import fnmatch
import glob
import json
import os
import re
import sys

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..', '..'))
REQ_DIR = os.path.join(ROOT, 'docs', 'requirements')
INDEX = os.path.join(REQ_DIR, 'INDEX.md')
GAPS = os.path.join(ROOT, 'docs', 'GATE_GAPS.md')
PREFLIGHT = os.path.join(ROOT, 'infra', 'scripts', 'preflight.sh')

# The single reason string for "the link resolves, but nothing runs it". A NAMED CONSTANT
# because the proposed-shard rot check below must tell that case apart from a genuinely
# broken link, and it used to do so by matching prose: `'preflight never runs it' not in
# reason`. Rewording the message therefore silently reclassified every not-yet-wired
# proposed shard as ROTTED — which is exactly what happened when the discovery gate landed
# and the wording changed. Compare against this constant, never against the text.
NOT_GATED = (
    "no gate runs this test — it is outside test_gate.py's SUITES and unnamed in "
    'preflight.sh, or it is quarantined in infra/scripts/known_failures.txt'
)
SKIP = {'INDEX.md', 'README.md'}

# Journey files = the real-stack e2e suites, discovered by convention (`test_e2e*.py`) so a NEW
# journey file can't silently escape orphan detection — the old hardcoded list was a blind spot.
CONF_DIR = os.path.join(ROOT, 'infra', 'scripts', 'journeys')
JOURNEY_TEST_FILES = sorted(
    os.path.relpath(p, ROOT) for p in glob.glob(os.path.join(CONF_DIR, 'test_e2e*.py'))
)

# A test link must name the method, not just a file — `path.py::Class::test_method`
# (class optional). A bare file path proves nothing and would rubber-stamp.
TEST_LINK_RE = re.compile(
    r'^(?P<path>\S+?\.(?:py|js|ts))(?:::(?P<cls>\w+))?::(?P<method>test_\w+)$'
)


def parse_frontmatter(text):
    """Parse the leading --- ... --- block into a dict. Lightweight; no yaml dep."""
    if not text.startswith('---'):
        return {}
    end = text.find('\n---', 3)
    if end == -1:
        return {}
    fm = {}
    for line in text[3:end].strip('\n').splitlines():
        if ':' not in line:
            continue
        key, _, val = line.partition(':')
        fm[key.strip()] = val.strip()
    return fm


def load_reqs():
    reqs = []
    for path in sorted(glob.glob(os.path.join(REQ_DIR, '*.md'))):
        if os.path.basename(path) in SKIP:
            continue
        with open(path) as f:
            fm = parse_frontmatter(f.read())
        if not fm.get('id'):
            continue
        fm['_file'] = os.path.relpath(path, ROOT)
        reqs.append(fm)
    return sorted(reqs, key=lambda r: r['id'])


def preflight_runs(relpath):
    """Gated must mean THE GATE RUNS IT. Verify preflight.sh references the linked test's
    module (python) or path (other). If there is no preflight.sh (e.g. the product port),
    there is nothing to check against — pass."""
    if not os.path.exists(PREFLIGHT):
        return True, ''
    with open(PREFLIGHT) as f:
        src = f.read()
    if relpath.endswith('.py'):
        dotted = relpath[:-3].replace('/', '.')
        # TWO dotted names, because the repo has two Python test runners and they disagree
        # about the root. `python -m unittest` is run from `services/`, so a runner
        # test is `runner.tests.X`. Django's runner (infra/scripts/backend_tests.sh)
        # is run from `services/backend/`, so a backend test is `<app>.X` — NOT
        # `backend.<app>.X`. Deriving only the first name reported every backend-linked
        # shard as UNGATED even where preflight demonstrably runs it, which turns this
        # audit's nag-list into noise and hides the shards that are genuinely unwired.
        # (Found by the review-sweep over PR #451.)
        candidates = []
        for prefix in ('services.backend.', 'services.'):
            if dotted.startswith(prefix):
                candidates.append(dotted[len(prefix) :])
        candidates.append(dotted)
        for mod in candidates:
            if re.search(re.escape(mod) + r'(?!\w)', src):
                return True, ''
    if relpath in src or os.path.basename(relpath) in src:
        return True, ''
    if _npm_test_covers(src, relpath):
        return True, ''
    # preflight.sh is no longer the ONLY gate. infra/scripts/test_gate.py DISCOVERS every
    # hermetic suite, so a test can be genuinely gated without anyone having added a line
    # to preflight — which was the whole point of replacing the enumeration. Naming a
    # module in preflight remains sufficient; it is no longer necessary.
    if _discovery_runs(relpath):
        return True, ''
    return False, NOT_GATED


def _discovery_runs(relpath):
    """Does infra/scripts/test_gate.py discover and actually ASSERT this test file?

    Two conditions, and the second one matters as much as the first:
      1. the file sits under one of test_gate's SUITES and is not excluded from it, and
      2. it is not listed in known_failures.txt.

    (2) is the point. A quarantined test is executed but its result is tolerated, so it
    proves nothing about the requirement linked to it. Counting it as "gated" would let a
    blessed requirement rest on a test that is known to fail — precisely the rubber-stamp
    this audit exists to prevent.
    """
    try:
        import test_gate
    except ImportError:
        return False

    if not relpath.endswith('.py'):
        return False

    # (1) under a discovered root, and not one of the modules preflight owns
    module = os.path.basename(relpath)[:-3]
    covered = False
    for _name, kind, spec, skip in test_gate.SUITES:
        root = (
            os.path.join('services', spec)
            if kind == 'unittest'
            else spec
            if kind == 'unittest-root'
            else None
        )
        if kind == 'django':
            if any(relpath.startswith(f'services/backend/{app}/') for app in spec.split()):
                covered = True
        elif root and relpath.startswith(root.rstrip('/') + '/'):
            if module not in skip:
                covered = True
    if not covered:
        return False

    # (2) not quarantined — any known failure inside this file disqualifies it
    known = os.path.join(ROOT, 'infra', 'scripts', 'known_failures.txt')
    if os.path.exists(known):
        dotted = relpath[:-3].replace('/', '.')
        tail = dotted.split('.')
        for line in open(known):
            line = line.split('#', 1)[0].strip()
            if line and f'.{module}.' in f'.{line}.' and tail[-1] == module:
                return False
    return True


def _npm_test_covers(preflight_src, relpath):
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


def _method_body(src, defn):
    """The body lines of a method: everything after its (maybe wrapped) signature's `:`."""
    lines = src[defn.start() :].splitlines()
    if not lines:
        return ''
    indent, body = len(lines[0]) - len(lines[0].lstrip()), []
    sig = next((i for i, ln in enumerate(lines) if ln.split('#', 1)[0].rstrip().endswith(':')), 0)
    for line in lines[sig + 1 :]:
        if not line.strip():
            continue
        if len(line) - len(line.lstrip()) <= indent:
            break
        body.append(line)
    return '\n'.join(body)


#: A whole-file suite link — no `::method`, because the runner has no per-method node id worth
#: naming. `node --test file.js` runs the file; its test names are descriptive strings
#: ('installs only when the version matches'), not `test_*` identifiers, so the Python-shaped
#: `path::Class::test_method` link can never be written for one.
_WHOLE_FILE_SUITE_RE = re.compile(r'^(?P<path>\S+?\.(?:test|spec)\.(?:js|mjs|cjs|ts|tsx))$')


def _check_whole_file_suite(test):
    """A non-Python suite linked as a whole file. Returns (ok, reason), or (False, '') when this
    is not that shape at all — so the caller can fall through to its own error.

    WHY THIS EXISTS. R80's gate is `apps/desktop/test/ota.test.js`, which preflight runs as part
    of the desktop suite. The link is genuinely gated, but `TEST_LINK_RE` demands a `::test_x`
    suffix, so the audit called it malformed, treated a real gate as UNGATED, and `--strict`
    went red the moment a human blessed the shard. That is the worst possible failure for this
    script: it punished someone for blessing a requirement that WAS covered, which teaches people
    to bless less.

    The checks that still apply are the ones that mean anything here: the file exists, it
    actually declares tests, and preflight runs it. The per-method checks (class present, body
    asserts something, not decorated `@skip`) are Python-shaped and are deliberately not faked —
    `node --test` fails the suite on an empty or throwing test, so the runner enforces at run
    time what the static check enforces for Python.
    """
    m = _WHOLE_FILE_SUITE_RE.match(test)
    if not m:
        return False, ''
    relpath = m.group('path')
    abspath = os.path.join(ROOT, relpath)
    if not os.path.exists(abspath):
        return False, 'test file missing: ' + relpath
    with open(abspath) as f:
        src = f.read()
    if not re.search(r'\b(?:test|it|describe)\s*\(', src):
        return False, 'no tests declared in ' + relpath
    return preflight_runs(relpath)


def check_test(test):
    """Verify a `test:` link. Returns (ok, reason). Empty/UNGATED -> not gated."""
    if not test or test.upper() == 'UNGATED':
        return False, 'no test linked'
    m = TEST_LINK_RE.match(test)
    if not m:
        ok, reason = _check_whole_file_suite(test)
        if ok or reason:
            return ok, reason
        return False, 'malformed test link (want path/to/test.py::Class::test_method): ' + test
    relpath, cls, method = m.group('path'), m.group('cls'), m.group('method')
    abspath = os.path.join(ROOT, relpath)
    if not os.path.exists(abspath):
        return False, 'test file missing: ' + relpath
    with open(abspath) as f:
        src = f.read()
    if cls and not re.search(r'^[ \t]*class[ \t]+%s\b' % re.escape(cls), src, re.M):
        return False, 'class not found in file: ' + cls
    defn = re.search(r'^[ \t]*(?:async[ \t]+)?def[ \t]+%s[ \t]*\(' % re.escape(method), src, re.M)
    if not defn:
        # a substring hit in a comment/string is NOT a definition
        return False, 'test method not defined: ' + method
    # A skipped test gates nothing: scan the contiguous decorator block above the def.
    for line in reversed(src[: defn.start()].splitlines()):
        stripped = line.strip()
        if not stripped.startswith('@'):
            break
        if 'skip' in stripped.lower():
            return False, f'test is skipped ({stripped})'
    # A test that asserts nothing gates nothing — the empty-body hole static checks *can* catch.
    # (This is the cheap, deterministic slice of mutation testing; the full "break the code, confirm
    # the journey goes red" version stays a deferred Phase-3 item — see docs/requirements/README.md.)
    body = _method_body(src, defn)
    if not any(tok in body for tok in ('assert', '.fail(', 'raises', 'expect(')):
        return False, 'test asserts nothing (no assert / self.fail / raises / expect in its body)'
    return preflight_runs(relpath)


def journey_test_methods():
    """Map every test_* method in the journey files -> its file."""
    found = {}
    for rel in JOURNEY_TEST_FILES:
        abspath = os.path.join(ROOT, rel)
        if not os.path.exists(abspath):
            continue
        with open(abspath) as f:
            for m in re.finditer(r'^[ \t]*def (test_\w+)', f.read(), re.M):
                found[m.group(1)] = rel
    return found


def audit():
    reqs = load_reqs()
    ungated, gated, proposed, issues, rotted = [], [], [], [], []
    retired, pending_retirement = [], []
    referenced = set()
    seen_ids = {}

    for r in reqs:
        rid, rfile = r.get('id'), r['_file']
        if rid in seen_ids:
            issues.append(f'duplicate id {rid} ({seen_ids[rid]} and {rfile})')
        else:
            seen_ids[rid] = rfile
        status = r.get('status')
        if status not in ('blessed', 'proposed', 'retired'):
            issues.append(f"unknown status '{status}' in {rfile} (want blessed|proposed|retired)")
        # RETIRED: the behaviour it described is gone on purpose. It keeps its id and its
        # file so the id is never reused and the history stays readable, but it is not a
        # promise any more — so it is excluded from gated/ungated (never strict-fatal for
        # having no test), from the nag-list, and from `referenced`. That last one matters:
        # leaving a retired shard's link in `referenced` would keep a deleted journey's
        # method name alive and hide a real orphan.
        if status == 'retired':
            retired.append(r)
            continue
        # A RETIREMENT AWAITING A HUMAN. The implementer proposes and never blesses its own
        # work, so an agent that removes a feature cannot flip a blessed shard to `retired`
        # itself — it adds `retire_proposed:` and leaves the status alone. Without this
        # branch that shard is a blessed requirement whose test was deliberately deleted,
        # which is strict-fatal: the build would fail on exactly the bookkeeping it is
        # waiting for a human to do. Reported loudly in GATE_GAPS instead.
        if r.get('retire_proposed'):
            pending_retirement.append(r)
            continue
        if status != 'blessed':
            proposed.append(r)
            # A PROPOSED SHARD'S LINK IS STILL WORTH CHECKING. The gate deliberately only
            # ENFORCES blessed shards — an implementer proposing work in progress should not
            # fail the build. But a link rots during exactly that window, and blessing is
            # the moment the window closes and nobody re-reads it: R145 was one keystroke
            # from being blessed pointing at a method renamed hours earlier. So a broken
            # link on a proposed shard is REPORTED (never --strict-fatal), which makes the
            # rot visible while it is still cheap to fix.
            ptest = r.get('test', '')
            if ptest:
                referenced.add(ptest.split('::')[-1])
                pok, preason = check_test(ptest)
                # ONLY link-RESOLUTION failures. NOT_GATED (nothing runs it yet) is the normal
                # state of a proposed shard — wiring usually happens at bless time — and
                # reporting it here would bury the one case that matters under a dozen
                # lines nobody reads, which is how a nag-list stops being read at all.
                # What matters is a link that resolves to NOTHING: a missing file, a
                # missing class, a `def` that no longer exists, or a malformed link.
                if not pok and preason != NOT_GATED:
                    rotted.append(
                        f'{rid}: proposed, and its test link points at nothing — {preason} ({rfile})'
                    )
            continue
        test = r.get('test', '')
        if test:
            referenced.add(test.split('::')[-1])
        ok, reason = check_test(test)
        if ok:
            gated.append((r, ''))
            if r.get('gap_accepted'):
                issues.append(
                    f'{rid}: gap_accepted set but the requirement IS gated — remove it ({rfile})'
                )
        else:
            ungated.append((r, reason))

    all_methods = journey_test_methods()
    orphans = [(m, f) for m, f in sorted(all_methods.items()) if m not in referenced]

    return reqs, gated, ungated, proposed, orphans, issues, rotted, retired, pending_retirement


def main():
    strict = '--strict' in sys.argv
    check_only = '--check' in sys.argv
    if not os.path.isdir(REQ_DIR) or not load_reqs():  # registry kept outside git: marker only
        print('gate_audit: no shards under docs/requirements/ in this checkout — nothing to audit.')
        return 0

    reqs, gated, ungated, proposed, orphans, issues, rotted, retired, pending = audit()
    gated_files = {r['_file'] for r, _ in gated}
    index_txt = render_index(reqs, gated_files)
    gaps_txt = render_gaps(ungated, orphans, proposed, pending)

    if check_only:
        # Writes nothing — but a stale ledger is a silent lie, so verify it matches the shards.
        if _read(INDEX) != index_txt:
            issues.append(
                'docs/requirements/INDEX.md is STALE — run `python infra/scripts/gate_audit.py` to regenerate'
            )
        if _read(GAPS) != gaps_txt:
            issues.append(
                'docs/GATE_GAPS.md is STALE — run `python infra/scripts/gate_audit.py` to regenerate'
            )
    else:
        with open(INDEX, 'w') as f:
            f.write(index_txt)
        with open(GAPS, 'w') as f:
            f.write(gaps_txt)

    accepted = [(r, reason) for r, reason in ungated if r.get('gap_accepted')]
    unaccepted = [(r, reason) for r, reason in ungated if not r.get('gap_accepted')]

    print(
        f'gate_audit: {len(reqs)} requirements  |  {len(gated)} gated  |  {len(ungated)} ungated ({len(accepted)} accepted)  |  {len(proposed)} proposed  |  {len(retired)} retired ({len(pending)} awaiting a human)  |  {len(orphans)} orphan tests'
    )
    # A retirement a human has not signed off yet. NOT strict-fatal — see audit() — but it
    # must be impossible to forget, so it prints every run and lands in GATE_GAPS.
    for r in pending:
        print(
            '  RETIRE?  {}: {} — {}'.format(r.get('id'), r.get('title'), r.get('retire_proposed'))
        )
    for r, reason in ungated:
        tag = 'UNGATED*' if r.get('gap_accepted') else 'UNGATED '
        print('  {} {}: {} ({})'.format(tag, r.get('id'), r.get('title'), reason))
    if accepted:
        print('  (* = gap accepted by a human in the shard — tolerated, does not fail --strict)')
    for method, f in orphans:
        print(f'  ORPHAN   {method} ({f}) — no requirement')
    for issue in issues:
        print(f'  ISSUE    {issue}')
    # Informational, never --strict-fatal: a proposed shard is work in progress and must not
    # fail the build. But its link rots unnoticed precisely while it waits, and blessing is
    # the moment nobody re-reads it — so say so now, while it is cheap.
    for note in rotted:
        print(f'  ROTTED   {note}')
    if not check_only:
        print(f'  wrote {os.path.relpath(INDEX, ROOT)} and {os.path.relpath(GAPS, ROOT)}')

    if strict and (unaccepted or orphans or issues):
        print(
            f'gate_audit: FAILED (--strict) — {len(unaccepted)} unaccepted ungated, {len(orphans)} orphan, {len(issues)} issue(s).'
        )
        return 1
    return 0


def _read(path):
    """Current bytes of a generated ledger, or None. Stays on the AUDIT side of the split:
    `--check` compares what is on disk against what the renderer would write, and the
    renderer itself touches no filesystem."""
    if not os.path.exists(path):
        return None
    with open(path) as f:
        return f.read()


# Re-exported so `gate_audit.render_index` / `.render_gaps` keep resolving for any caller
# and for test_check_gate_audit.py — imported at the BOTTOM, the repo's split shape. It sits
# ABOVE the __main__ guard, not after it: `main()` calls both, and a module-run script
# executes the guard before anything below it.
from gate_audit_render import render_gaps, render_index  # noqa: E402, F401

if __name__ == '__main__':
    sys.exit(main())
