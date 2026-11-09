"""THE TOOL BLOCK HAS TWO SHAPES, AND A TURN GETS EXACTLY ONE.

Measured 2026-10-17 on a project's own MLX server (OpenAI dialect, no tool support): the
prompt said "you have read_file and grep_code", the turn offered no tools, and the model's
whole answer was `{"path": "calc.py"}` — a tool call in words, rendered as the reply. Plan
mode's second turn was an empty `<tool_code>` block. The model obeyed its prompt.

So the block now has a no-tools shape: the same product section, the no-tools note where
the catalog used to be, the same answer style. Neither shape may describe a tool it does
not offer, and neither may carry this repo's own dogfood vocabulary (the old "Domain
vocabulary" section named a Claude model id as "the default model", which a Qwen model on
a customer's server then answered with when asked its name).

Run from services/:
    python -m unittest llm_core.prompts.tests.test_toolhelp_shapes -v
"""

import unittest

from llm_core.prompts import toolhelp


class TwoShapesTestCase(unittest.TestCase):
    def setUp(self):
        self.with_tools = toolhelp._tool_instructions()
        self.without = toolhelp._no_tools_instructions()

    def test_the_tool_ful_shape_still_describes_both_tools(self):
        for name in (
            '## Available Tools',
            '### read_file',
            '### grep_code',
            'never narrate tool calls',
        ):
            self.assertIn(name, self.with_tools)
        self.assertNotIn('## No tools in this turn', self.with_tools)

    def test_the_no_tools_shape_describes_no_tool_at_all(self):
        for name in (
            'read_file',
            'grep_code',
            'Available Tools',
            'narrate tool calls',
            '[no matches]',
        ):
            self.assertNotIn(name, self.without)

    def test_the_no_tools_shape_says_the_note_once_and_forbids_a_written_call(self):
        self.assertEqual(self.without.count(toolhelp.NO_TOOLS_NOTE), 1)
        self.assertIn('## No tools in this turn', self.without)
        self.assertIn('`<tool_code>` block', self.without)
        self.assertIn('say which file you would need to read', self.without)
        # Plan mode on such a server invented `src/calc.py` and a `tests/test_utils.py`
        # that did not exist (2026-10-17): the tree is all it knows, and it must say so.
        self.assertIn('never describe what a file contains', self.without)

    def test_both_shapes_share_the_product_section_and_the_answer_style(self):
        for text in (self.with_tools, self.without):
            self.assertIn('## What this product does — never contradict this', text)
            self.assertIn('NEVER tell the user to apply a change by hand', text)
            self.assertIn('## Response style', text)
            self.assertIn('**Never output actual code**', text)
            self.assertIn('name the file, the function or class, the line range', text)

    def test_only_the_read_only_tools_sentence_differs_in_the_product_section(self):
        head_with = self.with_tools.split('## Available Tools')[0]
        head_without = self.without.split('## No tools in this turn')[0]
        self.assertIn('read-only tools on purpose', head_with)
        self.assertNotIn('read-only tools on purpose', head_without)
        self.assertIn('no tools at all', head_without)
        # Everything else in the section is word for word the same.
        self.assertEqual(
            head_with.replace(toolhelp._READ_ONLY_TOOLS_SENTENCE, toolhelp._NO_TOOLS_SENTENCE),
            head_without,
        )

    def test_neither_shape_carries_this_repo_s_own_vocabulary(self):
        for text in (self.with_tools, self.without):
            self.assertNotIn('Domain vocabulary', text)
            self.assertNotIn('claude-haiku', text)
            self.assertNotIn('ChatTab.tsx', text)

    def test_the_cloud_plane_reads_the_same_module(self):
        """`devtools.prompts` used to hold its own copy of this text; the two had already
        drifted by an example line. One module now, imported without Django."""
        import sys
        from pathlib import Path

        backend = Path(__file__).resolve().parents[3] / 'backend'
        if str(backend) not in sys.path:
            sys.path.append(str(backend))
        from devtools import prompts as cloud

        self.assertIs(cloud._tool_instructions, toolhelp._tool_instructions)
        self.assertIs(cloud._no_tools_instructions, toolhelp._no_tools_instructions)
        self.assertIs(cloud.NO_TOOLS_NOTE, toolhelp.NO_TOOLS_NOTE)


if __name__ == '__main__':
    unittest.main()
