"""THE TWO PLANES ADVERTISE ONE TOOL — the definitions handed to the model — and the extension
filter every chat runs.

Cloud chat's code tools run `llm_core.tools` on the project's box, the same code desktop chat
runs, so there is no second copy of the search to compare any more (the backend's own
`devtools/tools/` went with the backend clone, PR14). What can still drift is what each plane
TELLS the model: the tool-definition assignments in `services/backend/devtools/api/`
against the local ones — lifted by AST so the comparison needs no Django and no database.

Run:
    PYTHONPATH=services python -m unittest llm_core.tools.tests.test_grep_honesty_parity -v
"""

import ast
import tempfile
import unittest
from pathlib import Path

from integrations.database import chat_tool as chat_db
from llm_core import outputs as chat_out
from llm_core import tools as orch_tools
from llm_core.tools import grep_code
from llm_core.tools.tests.grep_harness import (
    _NEEDLE,
    _write,
    cloud_api_source,
    set_up_module,
    tear_down_module,
)

setUpModule = set_up_module
tearDownModule = tear_down_module


class ExtensionFilterTestCase(unittest.TestCase):
    """An `extension` argument can widen a search, never hide a match (FB-33 cause 8)."""

    def test_multi_dot_and_junk_spellings_FIND_the_file(self):
        """PARITY IS NOT ENOUGH — both copies were wrong the same way.

        `Path.suffix` is only the last dotted component, so `.d.ts` and `tar.gz` — the
        obvious answers to "which files?" — matched nothing and reported `scanned 0
        file(s)`. The previous version of this class asserted only that the two copies
        AGREED, and they agreed perfectly on returning [no matches] for a file that was
        right there. That is FB-33 reproduced inside the fix for FB-33, waved through by
        its own test.
        """
        base = tempfile.mkdtemp()
        root = Path(base) / 'repo'
        _write(root / 'src' / 'types.d.ts', f'export const label = "{_NEEDLE}"\n')
        _write(root / 'src' / 'bundle.tar.gz.txt', f'{_NEEDLE}\n')
        cases = (
            ('.d.ts', 'src/types.d.ts'),
            ('d.ts', 'src/types.d.ts'),
            ('*.d.ts', 'src/types.d.ts'),
            ('ts', 'src/types.d.ts'),  # plain suffix still works
            (['ts', 'tsx'], 'src/types.d.ts'),  # a real list, not a string
            ('ts,*', 'src/types.d.ts'),  # a wildcard ITEM widens
            ('z' * 200, 'src/types.d.ts'),  # nonsense widens, never narrows
            ('..', 'src/types.d.ts'),
            ('tar.gz.txt', 'src/bundle.tar.gz.txt'),
            # NB: plain 'tar.gz' is NOT here. It normalises fine, but `.gz` is a
            # fileclass BINARY_EXTENSION so archive.tar.gz is unsearchable whatever you
            # pass — citing it as proof the filter works (the docstring used to) is a
            # claim about a case that cannot pass.
        )
        for spelling, expected in cases:
            with self.subTest(extension=spelling):
                out = grep_code(_NEEDLE, extension=spelling, project_root=str(root))
                self.assertIn(expected, out, f'lost the file for extension={spelling!r}')

    def test_one_unreadable_item_widens_the_whole_list_rather_than_narrowing_it(self):
        """`'py,verylongextensionname'` used to quietly become `{'.py'}`.

        The invalid item was dropped, the valid one kept, and half the request was thrown
        away with nothing said — while the SAME argument alone correctly widened. That
        contradicts the invariant this module states about itself: an argument it cannot
        understand searches MORE, never less. A silent narrowing is how a match goes
        unreported, which is the whole subject of FB-33.
        """
        base = tempfile.mkdtemp()
        root = Path(base) / 'repo'
        _write(root / 'a.py', f'{_NEEDLE}\n')
        _write(root / 'b.verylongextensionname', f'{_NEEDLE}\n')
        out = grep_code(_NEEDLE, extension='py,verylongextensionname', project_root=str(root))
        self.assertIn('a.py', out)
        self.assertIn(
            'b.verylongextensionname',
            out,
            'the unreadable item was dropped and the filter narrowed',
        )
        self.assertIsNone(orch_tools._normalise_extensions('py,verylongextensionname'))

    def test_a_filter_never_matches_a_shorter_ending_by_accident(self):
        base = tempfile.mkdtemp()
        root = Path(base) / 'repo'
        _write(root / 'a.ts', f'{_NEEDLE}\n')
        _write(root / 'b.tsx', f'{_NEEDLE}\n')
        out = grep_code(_NEEDLE, extension='.ts', project_root=str(root))
        self.assertIn('a.ts', out)
        self.assertNotIn('b.tsx', out)


def _cloud_tool_defs():
    """`CHAT_TOOL_DEFINITIONS` out of services/backend/devtools/api/__init__.py WITHOUT Django.

    api.py imports the world; the four assignments under test do not. Lifting exactly
    those four statements is what lets the gate compare the cloud tool definitions
    against the local ones with no database anywhere near it."""
    # api.py split into api_*.py siblings (2026-08-21); the tool definitions moved with
    # their routes, so read the whole family rather than the parent alone.
    src = cloud_api_source()
    tree = ast.parse(src)
    wanted = (
        '_GREP_TOOL_DESCRIPTION',
        '_GREP_EXTENSION_ARG_DESCRIPTION',
        '_GREP_PATH_ARG_DESCRIPTION',
        'CHAT_TOOL_DEFINITIONS',
    )
    # `chat_db` and `chat_out`, because `CHAT_TOOL_DEFINITIONS` carries `chat_db.SPEC` and
    # `chat_out.SPEC` themselves rather than copies of the database and file tools'
    # definitions (Phases 3 and 4) — both modules are plane-neutral and this gate already
    # runs with `integrations` and `llm_core` importable. Seeding the names keeps the lift
    # to four statements and no Django.
    ns: dict = {'chat_db': chat_db, 'chat_out': chat_out}
    for node in tree.body:
        if (
            isinstance(node, ast.Assign)
            and len(node.targets) == 1
            and isinstance(node.targets[0], ast.Name)
            and node.targets[0].id in wanted
        ):
            exec(compile(ast.Module(body=[node], type_ignores=[]), 'api.py', 'exec'), ns)
    missing = [n for n in wanted if n not in ns]
    assert not missing, f'api.py no longer defines {missing}'
    return ns


class ToolDefinitionTestCase(unittest.TestCase):
    """Both planes must ADVERTISE `path`, or the model never learns it exists.

    This used to compare `prompts_chat.CHAT_TOOL_DEFINITIONS` against the cloud list.
    That constant had ZERO production consumers — the local plane registers its tools
    through the Agent SDK's `@tool` decorator inside `_run_async` — so dropping `path`
    from the registration that actually ships was green. The constant is now deleted and
    this reads the real one.
    """

    def _cloud_grep_def(self):
        defs = _cloud_tool_defs()['CHAT_TOOL_DEFINITIONS']
        return next(d for d in defs if d['name'] == 'grep_code')

    def _live_local_registration(self):
        """The source of the `@tool('grep_code', …)` call that actually ships.

        A source assertion is weaker than calling the thing, and it is what is available:
        the decorated tools are closures built inside `toolset._catalog` at query time
        (moved out of `_run_async` on 2026-09-12, when the source proxies joined it), so
        there is no object to inspect without booting the SDK and a subprocess. It is
        paired with ToolCallLoggingTestCase, which drives the handler behind it for real
        — between them, dropping `path` from either half goes red.
        """
        import inspect

        from llm_core.harnesses.claude import toolset

        src = inspect.getsource(toolset._catalog)
        start = src.index("@tool('grep_code'")
        return src[start : src.index('async def _grep_code', start)]

    def test_the_live_local_registration_declares_path(self):
        reg = self._live_local_registration()
        self.assertIn(
            "'path': str", reg, 'the shipped grep_code registration no longer accepts `path`'
        )
        self.assertIn(
            '_GREP_TOOL_DESCRIPTION',
            reg,
            'the shipped registration has forked from the shared description',
        )

    def test_the_cloud_definition_declares_path(self):
        props = self._cloud_grep_def()['input_schema']['properties']
        self.assertIn('path', props)
        self.assertIn('subdirectory', props['path']['description'])

    def test_both_planes_describe_the_same_tool(self):
        from llm_core.prompts.chat import (
            _GREP_EXTENSION_ARG_DESCRIPTION,
            _GREP_PATH_ARG_DESCRIPTION,
            _GREP_TOOL_DESCRIPTION,
        )

        cloud = self._cloud_grep_def()
        self.assertEqual(cloud['description'], _GREP_TOOL_DESCRIPTION)
        props = cloud['input_schema']['properties']
        self.assertEqual(props['path']['description'], _GREP_PATH_ARG_DESCRIPTION)
        self.assertEqual(props['extension']['description'], _GREP_EXTENSION_ARG_DESCRIPTION)

    def test_the_dead_constant_stays_dead(self):
        # If someone re-adds it, the gate goes back to guarding a decoy.
        from llm_core import prompts_chat

        self.assertFalse(
            hasattr(prompts_chat, 'CHAT_TOOL_DEFINITIONS'),
            'prompts_chat.CHAT_TOOL_DEFINITIONS is dead weight the gate '
            'once guarded instead of the shipped registration',
        )

    def test_the_description_warns_that_no_matches_is_not_absence(self):
        from llm_core.prompts.chat import _GREP_TOOL_DESCRIPTION

        self.assertIn('never', _GREP_TOOL_DESCRIPTION)
        self.assertIn("'absent from the repository'", _GREP_TOOL_DESCRIPTION)


if __name__ == '__main__':
    unittest.main()
