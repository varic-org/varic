"""THE PROMPT A NO-TOOLS TURN SENDS, AND WHERE THE ARCHITECTURE DOC COMES FROM.

Two defects measured 2026-10-17 on a project's own MLX server:

  • `assemble_system_prompt()` always appended the tool catalog, and `chat_stream` then
    appended the no-tools note after it — a contradiction the model resolved by writing
    the tool call as text. `tools=False` now builds the no-tools shape, and the stream
    route decides it BEFORE assembling (`test_the_stream_route_decides_before_assembling`).
  • `_read_system_architecture()` resolved `.claude/system-architecture.md` against this
    PROCESS's checkout (`services/backend/.claude/…`), never the project's, and warned on
    every turn. With a reader it now reads the project's own file, and a reader that
    cannot answer yields the placeholder quietly.

Run: bash infra/scripts/backend_tests.sh devtools.tests.test_chat_no_tools_prompt
"""

from unittest.mock import patch

from django.test import SimpleTestCase

from ..api import chat_stream
from ..prompts import assemble, assemble_system_prompt


class _Reader:
    offline = False
    box_name = 'box'

    def __init__(self, answers):
        self.answers = answers
        self.asked = []

    def read(self, path):
        self.asked.append(path)
        return self.answers.get(path, '[error] no such file')

    def tree(self):
        return 'calc.py\nREADME.md'

    def prefetch(self, calls):
        pass


class NoToolsShapeTestCase(SimpleTestCase):
    def test_the_default_prompt_still_offers_the_tools(self):
        prompt = assemble_system_prompt(project_root=None)
        self.assertIn('### read_file', prompt)
        self.assertNotIn('## No tools in this turn', prompt)

    def test_tools_false_builds_the_no_tools_shape(self):
        prompt = assemble_system_prompt(project_root=None, tools=False)
        self.assertIn('## No tools in this turn', prompt)
        self.assertIn(assemble.prompts.NO_TOOLS_NOTE, prompt)
        for name in ('### read_file', '### grep_code', 'Available Tools', 'narrate tool calls'):
            self.assertNotIn(name, prompt)

    def test_the_no_tools_shape_keeps_the_read_only_and_answer_shape_rules(self):
        prompt = assemble_system_prompt(project_root=None, tools=False)
        self.assertIn(assemble._READ_ONLY_RULE.strip(), prompt)
        self.assertIn(assemble._ANSWER_SHAPE_RULE.strip(), prompt)
        self.assertLess(
            prompt.index('## No tools in this turn'), prompt.index(assemble._READ_ONLY_RULE.strip())
        )

    def test_the_note_is_said_once_in_the_whole_prompt(self):
        prompt = assemble_system_prompt(project_root=None, tools=False)
        self.assertEqual(prompt.count(assemble.prompts.NO_TOOLS_NOTE), 1)


class ArchitectureDocFromTheProjectTestCase(SimpleTestCase):
    def test_a_reader_answers_with_the_project_s_own_doc(self):
        reader = _Reader({'.claude/system-architecture.md': '# Acme\n\nA shop.\n'})
        text = assemble._read_system_architecture(reader=reader)
        self.assertEqual(text, '# Acme\n\nA shop.\n')
        self.assertEqual(reader.asked, ['.claude/system-architecture.md'])

    def test_a_reader_that_cannot_answer_yields_the_placeholder_without_a_warning(self):
        reader = _Reader({})
        with self.assertNoLogs('varic.devtools.prompts', level='WARNING'):
            text = assemble._read_system_architecture(reader=reader)
        self.assertEqual(text, assemble._arch_placeholder())

    def test_an_offline_reader_is_not_asked_and_yields_the_placeholder(self):
        reader = _Reader({'.claude/system-architecture.md': 'stale'})
        reader.offline = True
        text = assemble._read_system_architecture(reader=reader)
        self.assertEqual(text, assemble._arch_placeholder())
        self.assertEqual(reader.asked, [])

    def test_the_prompt_carries_the_project_s_doc_not_this_checkout_s(self):
        reader = _Reader({'.claude/system-architecture.md': '# Acme storefront\n'})
        with patch.object(assemble, '_get_claude_dir') as walked:
            prompt = assemble_system_prompt(reader=reader)
        self.assertIn('# Acme storefront', prompt)
        walked.assert_not_called()

    def test_without_a_reader_the_old_path_walk_still_runs(self):
        """The reader-less callers (tests, scripts) keep the placeholder they always had."""
        text = assemble._read_system_architecture(project_root=None)
        self.assertIn('System Architecture', text)


class StreamRouteDecidesBeforeAssemblingTestCase(SimpleTestCase):
    def test_the_stream_route_decides_before_assembling(self):
        """The decision is made from `vendor` and `can_tool` BEFORE `assemble_system_prompt`
        is called, and passed in as `tools=` — a prompt assembled first and patched after is
        exactly the contradiction this replaces. Read off the source: the call order is the
        contract."""
        import inspect

        src = inspect.getsource(chat_stream)
        decide = src.index('no_tools = not can')
        build = src.index('assemble_system_prompt(')
        self.assertLess(decide, build)
        self.assertIn('tools=not no_tools', src)
        self.assertNotIn('NO_TOOLS_NOTE', src)
