"""A FAKE RUNNER MAY NOT PIN A STALE COPY OF THE REAL RUNNER'S PARAMETER LIST.

THE FAILURE THIS EXISTS FOR, exactly as it happened. C4 added `on_status` to
`run_completion` so a CLI driver's image-drop notice could reach the user. Four hand-written
fakes had copied the parameter list by hand and did not have it. None of them failed as
a *signature* error, which is what would have named the cause in one line. They failed as
a wrong ANSWER — the call raised deep inside a wrapper, got swallowed, and surfaced as an
empty reply, which became no ops, which became no slow span. Three tests went red in
three different files, each accusing the feature under test.

`test_tape.RealCallShapeTest.test_signature_matches_the_real_runner` is the only thing
that ever named the real cause, and it covers exactly three objects: TapeRecorder,
TapeRunner and its own `_StubRunner`. Meanwhile 80 fake `run_turn`/`run_completion`
definitions live in this suite. That guard was right and too small.

WHY A STATIC SCAN, NOT AN IMPORT-AND-INSPECT. Most of these fakes are declared INSIDE a
test method (`class _Fake:` two frames down), so they are not reachable as attributes of
anything — there is nothing to `inspect.signature`. Parsing is what can see them all,
and it needs no test to run, no fixture to construct and no network.

THE RULE. A fake either:
  * accepts everything the real runner passes — by name, or by absorbing it in
    `**kwargs`, which is the honest one-word answer for a fake that does not care; or
  * carries `# drift-ok: <reason>` on or just above its `def`, for the handful whose
    whole point is to BE an old shape (the seam's compatibility branches are tested by
    fakes that deliberately lack a kwarg — banning those would delete the test).

`**kwargs` is not a loophole. A fake that absorbs an argument it ignores was already
going to ignore it; what it can no longer do is turn a new parameter into a TypeError
that arrives disguised as the feature being broken. And a fake that DOES care about the
new parameter still has to be updated — but now it is updated because a red test named
the parameter, not because someone traced an empty string back through three layers.

Run from services/:
    python3 -m unittest llm_core.tests.test_fake_runner_drift -v
"""

import ast
import inspect
import os
import re
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
SERVICES = os.path.dirname(os.path.dirname(HERE))
ROOT = os.path.dirname(SERVICES)
sys.path.insert(0, SERVICES)

from llm_core import agent_sdk  # noqa: E402

# The methods a fake runner stands in for. `_AgentSDKRunner` is the reference because it
# is the one every other driver's contract test already pins itself against
# (test_codex_runner_contract asserts byte-identity).
METHODS = ('run_turn', 'run_completion')

# WHERE FAKES LIVE: every `tests/` package under services/. NOT scanned: `services/preview_core/seams.py`, whose `run_completion` is a
# different Protocol entirely (`(project, system, prompt, model, images, max_tokens)`) for
# a different seam — measuring it against this signature would assert a falsehood.
#
# ALSO NOT SCANNED, AND THIS ONE IS LOAD-BEARING: the REAL drivers in
# `services/llm_core/`. `CLAUDE_ONLY_RUN_TURN_PARAMS` (diff_context, read_scope, tools)
# are deliberately unaccepted on CodexRunner, and
# `test_codex_runner_contract.test_the_claude_only_parameters_are_LOUDLY_unaccepted_here`
# asserts they raise TypeError rather than being swallowed — a runner that absorbed
# `diff_context` would run a review with no diff. Applying this file's rule to them
# would demand exactly the `**kwargs` that test forbids. Fakes and drivers want opposite
# things here, on purpose: a driver must refuse what it cannot honour, a fake must not
# fail a caller over an argument it merely ignores.
SCAN_ROOTS = tuple(
    os.path.join(dirpath, 'tests')
    for dirpath, dirnames, _ in os.walk(SERVICES)
    if 'tests' in dirnames and 'node_modules' not in dirpath
)
# Extra files outside SCAN_ROOTS. Empty since the preview removal took
# `infra/scripts/e2e_preview_live_fixture.py`, which was the only entry. Kept as a tuple
# rather than deleted: the next fake runner written outside these roots belongs here, and
# `_python_files` already skips a path that does not exist.
SCAN_FILES = ()

MARKER = 'drift-ok:'


def _real_params(method):
    sig = inspect.signature(getattr(agent_sdk._AgentSDKRunner, method))
    return [name for name in sig.parameters if name != 'self']


def _python_files():
    for root in SCAN_ROOTS:
        for dirpath, dirnames, filenames in os.walk(root):
            dirnames[:] = [d for d in dirnames if d != '__pycache__']
            for name in sorted(filenames):
                if name.endswith('.py'):
                    yield os.path.join(dirpath, name)
    for path in SCAN_FILES:
        if os.path.isfile(path):
            yield path


_CLASS_LINE = re.compile(r'^\s*class\s+\w+.*:\s*$')


def _preamble(lines, node):
    """The comment block that introduces this def, walking up past the enclosing
    `class Foo:` line and any blank lines.

    Not a fixed window: a fake declared inside a test method is usually preceded by
    `class _Old:` and the explanation sits above THAT, so a three-line lookback missed
    exactly the case the marker exists for. Stops at the first line of real code, so a
    marker cannot leak from an unrelated fake further up the file."""
    first = min([node.lineno] + [d.lineno for d in node.decorator_list])
    out, i = [lines[first - 1]] if first - 1 < len(lines) else [], first - 2
    while i >= 0:
        line = lines[i]
        stripped = line.strip()
        if stripped and not stripped.startswith('#') and not _CLASS_LINE.match(line):
            break
        out.append(line)
        i -= 1
    return out


def _marked(lines, node):
    return any(MARKER in line for line in _preamble(lines, node))


def _find_fakes():
    """Every `run_turn` / `run_completion` definition in the scanned tree.

    Yields (path, lineno, method, accepted_names, has_var_kwargs, marked)."""
    for path in _python_files():
        with open(path, encoding='utf-8') as fh:
            source = fh.read()
        lines = source.splitlines()
        try:
            tree = ast.parse(source, path)
        except SyntaxError:  # pragma: no cover — a broken file is another test's problem
            continue
        for node in ast.walk(tree):
            if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                continue
            if node.name not in METHODS:
                continue
            args = node.args
            names = {a.arg for a in args.posonlyargs + args.args + args.kwonlyargs}
            yield (
                path,
                node.lineno,
                node.name,
                names,
                args.kwarg is not None,
                _marked(lines, node),
            )


class _FakeNode:
    """Just enough of an ast node for `_preamble` to re-read a def by line number."""

    decorator_list = ()

    def __init__(self, lineno):
        self.lineno = lineno


class FakeRunnerDriftTest(unittest.TestCase):
    def test_the_scan_actually_finds_the_fakes(self):
        """A guard that silently matches nothing is worse than no guard — it reads as
        coverage. The floor is deliberately well under the real count (16 today) so a
        legitimate cleanup does not fail this, while a broken path or a bad walk does."""
        found = list(_find_fakes())
        self.assertGreater(
            len(found),
            8,
            'the fake scan found almost nothing — SCAN_ROOTS is probably wrong, '
            'and a guard that matches nothing looks exactly like a passing one',
        )
        self.assertTrue(
            any(p.endswith('test_tape.py') for p, *_ in found),
            "the scan misses test_tape.py, which is where this guard's ancestor lives",
        )

    def test_no_fake_pins_a_stale_parameter_list(self):
        """THE GUARD. Every fake must be able to receive what the real runner is given.

        The fix when this goes red is one of two words: add `**kw` to the fake if it does
        not care about the new parameter, or add the parameter if it does. What it must
        never be is "the caller stopped passing it"."""
        real = {method: _real_params(method) for method in METHODS}
        offenders = []
        for path, lineno, method, names, has_var_kwargs, marked in _find_fakes():
            if has_var_kwargs or marked:
                continue
            missing = [name for name in real[method] if name not in names]
            if missing:
                rel = os.path.relpath(path, ROOT)
                offenders.append(f'{rel}:{lineno} {method} cannot accept {missing}')
        self.assertEqual(
            offenders,
            [],
            'these fakes pin a parameter list the real runner has moved past. Add '
            '`**kw` (if the fake does not care) or the parameter itself (if it does); '
            f'mark a deliberately-old fake with `# {MARKER} <why>`:\n  ' + '\n  '.join(offenders),
        )

    def test_a_deliberately_old_fake_must_say_why(self):
        """The escape hatch may not become the norm. A marker with no sentence after it
        is a suppression, and a suppression nobody has to justify is how a ratchet turns
        back into an ignore list."""
        bare = []
        for path, lineno, _method, _names, has_var_kwargs, marked in _find_fakes():
            if not marked or has_var_kwargs:
                continue
            with open(path, encoding='utf-8') as fh:
                lines = fh.read().splitlines()
            window = _preamble(lines, _FakeNode(lineno))
            reason = ''.join(line.split(MARKER, 1)[1] for line in window if MARKER in line)
            if len(reason.strip()) < 12:
                bare.append(f'{os.path.relpath(path, ROOT)}:{lineno}')
        self.assertEqual(bare, [], f'`# {MARKER}` without a real reason is a suppression: {bare}')


if __name__ == '__main__':
    unittest.main()
