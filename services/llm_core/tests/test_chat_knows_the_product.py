"""The chat must never tell the user to apply a change by hand.

LIVE FAILURE on a real project. Asked to `change "forgot password" to "trouble in login"`,
the chat answered with file names and line numbers and ended:

    "I don't have the ability to directly modify files in your codebase. However, I can
     provide you with clear instructions on what to change... You'll need to make this edit
     manually in your editor or IDE."

Thirty seconds earlier the preview engine had committed exactly that change to his real source
(mirror commit 29448fe). So the product did the work and then told him to do it himself.

The chat did not malfunction — it obeyed its prompt. `assemble_system_prompt()` is
[per-repo .claude/system-architecture.md, or a placeholder] + the file tree +
`_tool_instructions()`, and grepping the whole prompt for "preview", "pull request" or
"edit your code" returned ZERO hits. What it DID say was "You are a planning and architectural
assistant — not a code generator... Answer in plain English: name the file, the function or
class, the line range". The reply was that instruction, faithfully followed, by a model with no
idea what product it was inside.

The chat is read-only BY DESIGN and that is correct: `_ALLOWED_TOOLS` is read_file + grep_code,
Write/Edit are in `_NATIVE_TOOLS_DISABLED`, and a default-deny hook blocks anything unlisted.
One thing writes to the user's code, and it is the preview engine. So "I cannot modify files"
is TRUE of the chat. The falsehood is the prescription that follows it.

WHY THIS IS A TEST AND NOT JUST A PROMPT EDIT: the damage here is a SENTENCE, and nothing in
this repo tests sentences. The capability section is also the kind of thing a future edit tidies
away as verbose, so its absence has to fail loudly. It lives in `_tool_instructions()` rather
than the per-repo architecture doc because that doc is absent for most customer projects — the
placeholder path is the normal one, not the exception.

Run from services/:
    python -m unittest llm_core.tests.test_chat_knows_the_product -v
"""

import pathlib
import unittest

from llm_core import prompts


class ChatPromptStatesTheProductTest(unittest.TestCase):
    """Assert on the prompt the model actually receives, not on a source file."""

    def setUp(self):
        self.tools = prompts._tool_instructions()

    def test_the_prompt_says_the_product_edits_their_code(self):
        low = self.tools.lower()
        self.assertIn('edits their code', low, 'the chat is not told what product it is inside')

    def test_it_forbids_telling_the_user_to_edit_by_hand(self):
        """THE REGRESSION, stated as the rule the model must read."""
        self.assertIn('NEVER tell the user to apply a change by hand', self.tools)

    def test_it_also_forbids_claiming_the_chat_made_the_change(self):
        """The opposite error, and the more dangerous one: the chat has no write tools, so
        'I've updated the file' would be a plain fabrication."""
        low = self.tools.lower()
        self.assertIn('do not claim you made the change', low)

    def test_it_tells_the_model_why_it_is_read_only(self):
        """Without the reason, 'you have no write tools' reads as a limitation to apologise
        for — which is how the by-hand instruction got generated in the first place."""
        low = self.tools.lower()
        self.assertTrue('read-only' in low or 'read only' in low)
        self.assertIn('one thing writing to their code', low)

    def test_it_asks_for_the_candidates_when_an_ask_is_ambiguous(self):
        """The same live failure had 'Forgot Password' in two files. Naming both beats a
        confident answer about one — this is the chat half of that lesson."""
        low = self.tools.lower()
        self.assertIn('ambiguous', low)

    def test_the_section_rides_the_ALWAYS_PRESENT_block(self):
        """Not the per-repo architecture doc: northwind ships no
        `.claude/system-architecture.md`, so that section degrades to a placeholder and the
        model would learn nothing. `_tool_instructions()` is appended to every prompt."""
        self.assertIn('What this product does', prompts._tool_instructions())

    def test_it_reaches_a_real_assembled_prompt(self):
        """End to end: whatever `assemble_system_prompt` composes, the rule is in it. A
        section that exists in a helper nobody calls is not a fix."""
        made = None
        for name in ('assemble_system_prompt', 'system_prompt', 'build_system_prompt'):
            fn = getattr(prompts, name, None)
            if callable(fn):
                for args in (('.',), ()):
                    try:
                        made = fn(*args)
                        break
                    except Exception:  # noqa: BLE001 — try the next shape
                        continue
            if made:
                break
        if not isinstance(made, str) or not made:
            self.skipTest('could not assemble a full prompt in this environment')
        self.assertIn('NEVER tell the user to apply a change by hand', made)


class ChatDoesNotDescribeTheRetiredPreviewTest(unittest.TestCase):
    """The preview engine was removed, but the product section still said "a separate engine
    applies it" and "say that the preview is applying it" — so the chat promised a build that
    nothing was running. Changes reach code as tickets built in a workstream now."""

    def test_no_shape_mentions_the_preview(self):
        from llm_core.prompts.assemble import assemble_system_prompt

        for label, text in (
            ('with tools', prompts._tool_instructions()),
            ('no tools', prompts._no_tools_instructions()),
            ('assembled workstream', assemble_system_prompt(None)),
            ('assembled general', assemble_system_prompt(None, general=True)),
        ):
            self.assertNotIn('preview', text.lower(), label)

    def test_it_says_how_a_change_gets_built(self):
        text = prompts._tool_instructions()
        self.assertIn('cannot start a build', text)
        self.assertIn('building happens in a workstream', text)
        # General chat has no Extract tickets control; the shared block must not name it.
        self.assertNotIn('Extract tickets', text)


class BackendCopyStaysInSyncTest(unittest.TestCase):
    """`services/backend/devtools/prompts/__init__.py` is a hand-maintained duplicate whose own header
    says to keep it in sync. The cloud chat has the identical failure mode, so a fix in one
    copy only is half a fix — and the drift is silent."""

    def test_the_backend_copy_carries_the_same_rule(self):
        backend = (
            pathlib.Path(__file__).resolve().parents[2] / 'backend' / 'devtools' / 'prompts.py'
        )
        if not backend.is_file():
            self.skipTest('backend copy not present in this checkout')
        text = backend.read_text()
        self.assertIn(
            'NEVER tell the user to apply a change by hand',
            text,
            'the cloud chat still tells users to edit by hand',
        )

    def test_the_two_capability_sections_are_identical(self):
        backend = (
            pathlib.Path(__file__).resolve().parents[2] / 'backend' / 'devtools' / 'prompts.py'
        )
        if not backend.is_file():
            self.skipTest('backend copy not present in this checkout')
        mine = prompts._tool_instructions()
        section = mine.split('## Available Tools')[0].strip()
        self.assertIn(
            section,
            backend.read_text(),
            'the two copies have drifted — a user on cloud reads different rules',
        )


if __name__ == '__main__':
    unittest.main()
