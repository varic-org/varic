"""A JS test that reads a source file BY PATH must name a path that exists.

The third sibling of test_docs_contract / test_preflight_contract, and it exists
because the split marathon nearly landed this exact failure.

Several node tests assert on source TEXT rather than behaviour — they
`readFileSync` a `.ts`/`.tsx` and check that a substitution or a guard is wired
in. That is a legitimate technique here (it pins a wiring that has no runtime
seam), but it hard-codes a path into a tree that gets refactored, and unlike an
import NOTHING type-checks it: `tsc` never sees the string, and `npm run lint`
does not resolve it. On 2026-08-21 the `ChatTab.tsx` split deleted a file that
`transcript_body.test.mjs` read at line 152. It was caught by hand. Had it not
been, the break would have surfaced only in `preflight.sh` — a ~40-minute CI job
that is NOT the `frontend` job — so `npm run check` would have gone green.

Existence only, never content. Python asserting about JavaScript is deliberate:
these tests run under several different runners, and this is the one suite that
already gates the whole tree in seconds.

Run: python3 -m unittest test_source_path_refs
"""

import ast
import os
import re
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(os.path.dirname(HERE)))
APPS = os.path.join(ROOT, 'apps')

# `readFileSync(here, '../src/x/y.ts')` — the shape every one of these uses. The BASE
# variable is captured too, and that is not cosmetic: a literal is relative to whatever it
# was joined to, and resolving `join(PAGE, 'tabs.ts')` against the TEST's directory reports
# a file that exists as missing. The gate shipped that way and cried wolf over six real
# files in `chat_landing.test.mjs` and `chart_block.test.mjs` (fixed 2026-09-24) — a gate
# that reports phantom misses gets ignored exactly as fast as one that reports none.
_READ_JOIN = re.compile(r"""readFileSync\(\s*join\(\s*(\w+)\s*,\s*['"]([^'"]+)['"]""")

# `const here = dirname(fileURLToPath(import.meta.url))` — the one base every file has,
# and the root of the base map below.
_HERE_DEF = re.compile(
    r"""(?:const|let|var)\s+(\w+)\s*=\s*dirname\(\s*fileURLToPath\(\s*import\.meta\.url\s*\)\s*\)"""
)

# `const DIR = join(here, '../src/x/y')` — a base built from another base. It is a
# DIRECTORY read when the literal has no source suffix (the shape the docstring above
# recommends and `test-support/chat_family.mjs` uses: it makes the next split of a family
# invisible to the test), and a FILE read when it has one. Either way it also becomes a
# base other literals can be joined to.
_BASE_DEF = re.compile(
    r"""(?:const|let|var)\s+(\w+)\s*=\s*join\(\s*(\w+)\s*,\s*['"]([^'"]+)['"]\s*\)"""
)

# Only source-ish targets. A test writing/reading its own fixture under a temp
# dir is not a reference into the tree.
_SOURCE_SUFFIXES = ('.ts', '.tsx', '.js', '.jsx', '.mjs', '.json', '.py')

# ── the one-hop helper, which is the shape the gate SHIPPED BLIND TO ──────────
# `_READ_JOIN` above needs the literal INSIDE the `readFileSync(join(...))` call. Almost no
# frontend test writes it that way twice: the second read becomes a helper —
#
#     const read = (rel) => readFileSync(join(here, rel), 'utf8')
#     const TAB = read('../src/pages/DevToolsPage/IntegrationsTab/index.tsx')
#
# — and every literal after that is invisible. On 2026-09-07 the gate was executed against
# the tree: 6 references across 5 files, and `credential_save_stage.test.mjs` was not among
# them, though it reads THREE source files by path. One of them was
# `ProjectsPage/CredentialsModal.tsx`, which Phase 2 Step 6b then deleted — with the gate fixed
# first, so the move showed up as a reference to update rather than as a silent stale read. That is this repo's most expensive rule (*a stale glob silently matches nothing and
# the assertion passes over an empty haystack*) live inside the gate written to prevent it.
#
# So: find the helper, learn WHICH of its parameters is the path, and read the literals its
# callers pass in that position. ONE HOP, and only one — a helper built on another helper is
# a chain this does not follow, and reporting it as checked would be the same lie in a new
# place (the Python half below states the identical limit for its alias hop).
_HELPER_DEF = re.compile(
    r"""(?:const|let|var)\s+(\w+)\s*=\s*(?:async\s+)?(?:\(([^)]*)\)|(\w+))\s*=>"""
)
# The same read, with a VARIABLE where `_READ_JOIN` demands a literal. The base is
# captured for the same reason it is above: the helper's callers pass literals relative to
# whatever the HELPER joined them to, not to the test file.
_READ_JOIN_VAR = re.compile(r"""readFileSync\(\s*join\(\s*(\w+)\s*,\s*(\w+)\s*[,)]""")


def _arrow_body(text, at):
    """The source of the arrow function whose `=>` ends at `at`.

    A braced body is brace-matched; an expression body runs to the end of its line. Both
    shapes are live here (`read` is an expression, `load` is a block), and taking the rest of
    the file instead would attribute any later `readFileSync` to the wrong helper."""
    i = at
    while i < len(text) and text[i] in ' \t\r\n':
        i += 1
    if i >= len(text) or text[i] != '{':
        return text[at : text.find('\n', at) if '\n' in text[at:] else len(text)]
    depth = 0
    for j in range(i, len(text)):
        if text[j] == '{':
            depth += 1
        elif text[j] == '}':
            depth -= 1
            if depth == 0:
                return text[i : j + 1]
    return text[i:]


def _one_hop_helpers(text):
    """`{helper name: (base variable, index of the parameter that becomes the path)}`."""
    out = {}
    for m in _HELPER_DEF.finditer(text):
        name = m.group(1)
        params = [p.strip() for p in (m.group(2) or m.group(3) or '').split(',') if p.strip()]
        body = _arrow_body(text, m.end())
        for hit in _READ_JOIN_VAR.finditer(body):
            if hit.group(2) in params:
                out[name] = (hit.group(1), params.index(hit.group(2)))
                break
    return out


def _bases(text, path):
    """`{variable: absolute directory}` for every base a literal can be joined to.

    Seeded with the file's own `here`, then grown one assignment at a time. A variable this
    cannot resolve — a `mkdtempSync` temp dir, a path built by a function — is simply ABSENT,
    and every literal joined to it is skipped: a runtime-built path names nothing at rest and
    cannot rot, which is the rule the module docstring already states for the plain case.
    """
    bases = dict.fromkeys(_HERE_DEF.findall(text), os.path.dirname(path))
    for _ in range(4):  # one level per pass; four is deeper than anything in this tree
        for name, base, literal in _BASE_DEF.findall(text):
            if base in bases and name not in bases:
                bases[name] = os.path.normpath(os.path.join(bases[base], literal))
    return bases


def _top_level_args(text, at):
    """The argument sources of the call whose `(` sits at `at`, split at depth 0."""
    depth, args, start = 0, [], at + 1
    for i in range(at, len(text)):
        c = text[i]
        if c in '([{':
            depth += 1
        elif c in ')]}':
            depth -= 1
            if depth == 0:
                args.append(text[start:i])
                return args
        elif c == ',' and depth == 1:
            args.append(text[start:i])
            start = i + 1
    return args


def _helper_call_literals(text, name, index):
    """Every string literal passed to `name(...)` in the position that becomes the path."""
    out = []
    for m in re.finditer(rf'\b{re.escape(name)}\s*\(', text):
        args = _top_level_args(text, m.end() - 1)
        if len(args) <= index:
            continue
        lit = re.fullmatch(r"""\s*(['"])(.*?)\1\s*""", args[index], re.S)
        if lit:
            out.append(lit.group(2))
    return out


def _js_test_files():
    for app in sorted(os.listdir(APPS)) if os.path.isdir(APPS) else []:
        # `test-support/` too: node's runner treats every .mjs under `test/` as a test
        # file, so a shared loader has to live beside it rather than in it — and a loader
        # is exactly where a path into the tree hides.
        for sub in ('test', 'test-support'):
            tdir = os.path.join(APPS, app, sub)
            if not os.path.isdir(tdir):
                continue
            for dirpath, _dirs, files in os.walk(tdir):
                if 'node_modules' in dirpath:
                    continue
                for fn in files:
                    if fn.endswith(('.mjs', '.js', '.cjs')):
                        yield os.path.join(dirpath, fn)


def _refs():
    """[(test_file, literal, resolved_abspath, is_dir)] for every static path a JS test names."""
    out = []
    for path in _js_test_files():
        with open(path, encoding='utf-8') as fh:
            text = fh.read()
        bases = _bases(text, path)
        pairs = [(base, literal) for base, literal in _READ_JOIN.findall(text)]
        for name, (base, index) in _one_hop_helpers(text).items():
            pairs.extend((base, literal) for literal in _helper_call_literals(text, name, index))
        # A base is itself a reference: `const CHART = join(CHAT, 'ChartBlock.tsx')` names a
        # file, `const DIR = join(here, '../src/x')` names a directory, and both rot.
        assigned = [(base, literal) for _n, base, literal in _BASE_DEF.findall(text)]
        for base, literal in pairs + assigned:
            if base not in bases:
                continue  # a temp dir or a computed path — it names nothing at rest
            resolved = os.path.normpath(os.path.join(bases[base], literal))
            out.append(
                (
                    os.path.relpath(path, ROOT),
                    literal,
                    resolved,
                    not literal.endswith(_SOURCE_SUFFIXES),
                )
            )
    return out


def _referenced_paths():
    """[(test_file, literal, resolved_abspath)] for every static source FILE read."""
    return [(t, lit, r) for t, lit, r, is_dir in _refs() if not is_dir]


def _referenced_dirs():
    """[(test_file, literal, resolved_abspath)] for every static source DIRECTORY read."""
    return [
        (t, lit, r)
        for t, lit, r, is_dir in _refs()
        if is_dir and lit.startswith('.') and not os.path.splitext(lit)[1]
    ]


class JsTestSourceRefsResolveTest(unittest.TestCase):
    def test_every_source_path_read_by_a_js_test_exists(self):
        refs = _referenced_paths()
        # Guard the guard: if the scan finds nothing the regex has rotted and this
        # test would pass while checking nothing — the defect it exists to prevent.
        #
        # THE FLOOR IS NOT A TARGET. It was 5 when six node tests each read one .ts by
        # path; three of those became one DIRECTORY read (test-support/chat_family.mjs)
        # so a split of the ChatTab helpers family stops being invisible to them, and the
        # count fell to 3. Fewer single-file reads is the direction of travel, so the
        # floor tracks it down — the rot this catches is the scan finding NOTHING, and
        # the directory reads have their own floor below.
        #
        # It went UP to 20 on 2026-09-07 and that is the opposite of the trend above: those
        # reads were always there, in 13 files the scan could not see, because each went
        # through a one-hop helper. 6 refs across 5 files became 27 across 18. The floor is
        # set below the count on purpose — a test that stops reading a file is normal — but
        # far enough above the pre-fix 6 that losing the helper hop again fails here.
        #
        # It went up again to 91 on 2026-09-24 when the scan learned to resolve the BASE a
        # literal is joined to. Nothing new was written: those reads were always there, and
        # 6 of them were being reported as MISSING against files that exist. A floor set
        # under the true count, far enough above the previous 27 that losing base
        # resolution fails here rather than going quietly green.
        self.assertGreater(len(refs), 60, f'scanned only {len(refs)} source reads — regex rotted?')
        missing = [
            f'{test} -> {literal}'
            for test, literal, resolved in refs
            if not os.path.isfile(resolved)
        ]
        self.assertEqual(
            [],
            missing,
            'a node test reads a source file that does not exist. Nothing type-checks '
            'these strings, and the break only shows up in preflight, not in the '
            'frontend CI job:\n  ' + '\n  '.join(missing),
        )

    def test_every_source_directory_read_by_a_js_test_exists(self):
        dirs = _referenced_dirs()
        self.assertGreater(len(dirs), 9, 'scanned no directory reads — regex rotted?')
        missing = [
            f'{test} -> {literal}'
            for test, literal, resolved in dirs
            if not os.path.isdir(resolved)
        ]
        self.assertEqual(
            [],
            missing,
            'a node test reads a source DIRECTORY that does not exist. Reading the '
            'directory is what survives a split; it does not survive a RENAME, and '
            'nothing else checks the string:\n  ' + '\n  '.join(missing),
        )


if __name__ == '__main__':
    unittest.main()


# ── the Python half ───────────────────────────────────────────────────────────
# A PYTHON test can name a source file too, and this half exists because that
# went wrong here rather than in theory: `PreviewTab/index.tsx` and
# `DevToolsPage/index.tsx` were each split into a directory of siblings, and two
# suites reading them by path kept resolving while the code they assert on had
# moved next door. 66 passing tests became 17 failures + 18 errors in one step.
#
# The JS half above catches a path that STOPS RESOLVING. This half catches the
# same thing on the Python side. Neither catches a path that still resolves but
# no longer holds the code — for that, read a DIRECTORY (see `_family` in
# test_preview_invariants), which is what makes the next split invisible.

_SRC_SUFFIX = ('.ts', '.tsx', '.js', '.jsx', '.mjs', '.py')
_TOP_DIRS = ('apps', 'services', 'packages', 'infra', 'docs')


def _py_test_files():
    # services/ only. The checkers' own tests under infra/scripts/ BUILD synthetic
    # trees ('apps/frontend/src/Big.tsx' and friends) to exercise themselves — those
    # literals name fixtures that are supposed NOT to exist, so scanning them would
    # make this gate cry wolf on its first run.
    # The two exceptions under infra/ read the REAL tree and build no fixtures: the browser
    # journeys, and the catalog lockstep (the one python test left that names a script).
    yield os.path.join(HERE, 'test_model_catalog_lockstep.py')
    for base in ('services', os.path.join('infra', 'scripts', 'journeys')):
        root = os.path.join(ROOT, base)
        for dirpath, dirs, files in os.walk(root):
            dirs[:] = [d for d in dirs if d not in ('__pycache__', 'node_modules', '.venv')]
            for fn in files:
                if fn.startswith('test_') and fn.endswith('.py'):
                    yield os.path.join(dirpath, fn)


def _literal_paths(tree):
    """Repo-relative source paths built FROM A ROOT VARIABLE.

    Three shapes, all real in this tree: `os.path.join(_ROOT, 'apps', 'frontend', …)`,
    `root / 'apps/frontend/src/…'`, and the same via ONE local alias —
    `base = root / 'apps/frontend/src/pages/DevToolsPage'` followed by
    `base / 'ChatTab.tsx'`. The root operand is what makes it a reference into OUR
    tree — a bare string literal is not enough, because test FIXTURES are full of
    plausible-looking paths ('apps/web/pages/index.tsx' in a fake route table) that
    are supposed not to exist. Requiring the root variable is the difference between
    a gate and a nuisance.

    THE ALIAS HOP IS NOT A REFINEMENT — it is the hole this gate shipped with. The
    #509 ChatTab split deleted `DevToolsPage/ChatTab.tsx`, which
    `test_preview_responsive.py` read as `base / 'ChatTab.tsx'`. The literal starts
    with `ChatTab.tsx`, not a top-level directory, so the scan skipped it and the
    gate stayed green while every test in that class errored in `setUpClass`. One
    hop, and only one: an alias built from another alias is a chain this does not
    follow, and reporting it as checked would be the same lie in a new place."""
    found = set()
    # Pass 1: `<name> = <root-ish> / '<top-dir>/…'` — a directory alias, not a file.
    aliases = {}
    for node in ast.walk(tree):
        if not (isinstance(node, ast.Assign) and len(node.targets) == 1):
            continue
        target, value = node.targets[0], node.value
        if not (isinstance(target, ast.Name) and isinstance(value, ast.BinOp)):
            continue
        if not (isinstance(value.op, ast.Div) and isinstance(value.right, ast.Constant)):
            continue
        v = value.right.value
        if isinstance(v, str) and not v.endswith(_SRC_SUFFIX) and v.split('/')[0] in _TOP_DIRS:
            aliases[target.id] = v.rstrip('/')
    for node in ast.walk(tree):
        # <alias> / 'ChatTab.tsx'  ->  apps/…/DevToolsPage/ChatTab.tsx
        if (
            isinstance(node, ast.BinOp)
            and isinstance(node.op, ast.Div)
            and isinstance(node.left, ast.Name)
            and node.left.id in aliases
            and isinstance(node.right, ast.Constant)
            and isinstance(node.right.value, str)
            and node.right.value.endswith(_SRC_SUFFIX)
        ):
            found.add(f'{aliases[node.left.id]}/{node.right.value}')
    for node in ast.walk(tree):
        # os.path.join(<root>, 'apps', 'frontend', …, 'index.tsx')
        if isinstance(node, ast.Call) and node.args and not isinstance(node.args[0], ast.Constant):
            parts = [
                a.value
                for a in node.args[1:]
                if isinstance(a, ast.Constant) and isinstance(a.value, str)
            ]
            if (
                len(parts) == len(node.args) - 1
                and parts
                and parts[-1].endswith(_SRC_SUFFIX)
                and parts[0] in _TOP_DIRS
            ):
                found.add('/'.join(parts))
        # <root> / 'apps/frontend/src/…'
        if (
            isinstance(node, ast.BinOp)
            and isinstance(node.op, ast.Div)
            and isinstance(node.right, ast.Constant)
            and isinstance(node.right.value, str)
        ):
            v = node.right.value
            if v.endswith(_SRC_SUFFIX) and v.split('/')[0] in _TOP_DIRS:
                found.add(v)
    return found


class PyTestSourceRefsResolveTest(unittest.TestCase):
    def test_every_source_path_named_by_a_python_test_exists(self):
        refs = []
        for path in _py_test_files():
            try:
                tree = ast.parse(open(path, encoding='utf-8').read())
            except (OSError, SyntaxError):
                continue
            for rel in _literal_paths(tree):
                refs.append((os.path.relpath(path, ROOT), rel))
        # THE FLOOR IS NOT A TARGET — same rule as the JS half above: what this catches is
        # the scan finding NOTHING, not the count going down. It was 3 until the preview
        # removal took every other python-side source read with it (the client-contract
        # suites that held PreviewTab/*.ts against the server's frames, and the fake-runner
        # scan's reach into the preview e2e fixture). Exactly ONE is left —
        # test_model_catalog_lockstep naming infra/scripts/gen_model_catalog.py — so `> 0`
        # is the honest floor: it still fails loudly if the parse stops seeing anything,
        # which is the only rot this half can detect.
        self.assertGreater(len(refs), 0, f'scanned only {len(refs)} source paths — parse rotted?')
        missing = [f'{t} -> {r}' for t, r in refs if not os.path.exists(os.path.join(ROOT, r))]
        self.assertEqual(
            [],
            missing,
            'a python test names a source path that does not exist:\n  ' + '\n  '.join(missing),
        )
