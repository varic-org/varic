"""The EDIT tool — write authority, sandboxed and opt-in per turn (§9c).

THE ARGUMENT THIS IMPLEMENTS: ask a question of Claude Code and it makes the change in the
file. There should be no separate thing; the preview should work the way chat does.

That is right, and the diagnosis was narrower than "the preview is worse". Chat could always
READ the code — `read_file` and `grep_code`, tools it calls itself, over the whole repo. It
could not CHANGE it. So a second agent re-derived the change from prose, with a pre-computed
handout instead of a search tool, and the two disagreed. Same model, same repo, different
ACCESS. This is the tool that closes that gap.

WHAT IS ASSERTED HERE, and in this order because it is the order of risk:

  1. **WRITE AUTHORITY IS OPT-IN AND DEFAULT-DENIED.** A read-only turn cannot edit and cannot
     be talked into it — the authoritative gate is `evaluate_pretooluse`, not the tool list the
     CLI advertises. Registration and the allowed set widen from the SAME flag so they can
     never drift into "advertised but denied" (a model that keeps retrying a tool it is told
     exists) or, far worse, "denied but advertised".

  2. **THE SANDBOX HOLDS.** Path traversal, non-files, binaries and oversized files are refused
     BEFORE anything about the edit is considered — a traversal attempt must be told it
     traversed, not that its snippet was ambiguous.

  3. **AMBIGUITY IS REFUSED, NOT GUESSED.** A snippet that appears twice is the shape that
     silently edits the wrong line. The tool counts and says so.

  4. **EVERY REFUSAL IS A RETURNED STRING.** Same contract as `read_file`/`grep_code`: the
     model reads the result and has to be able to act on it. An exception would abort the turn
     and lose the answer the user was waiting for.

Run from services/:
    python -m unittest llm_core.tools.tests.test_edit_tool -v
"""

import os
import tempfile
import unittest

from llm_core import agent_sdk
from llm_core.tools import edit_file

LINK = '<a href="/reset">Forgot password</a>\n'


class WriteAuthorityIsOptInTest(unittest.TestCase):
    """The gate, in all four directions. This is the security-relevant half of the change."""

    def _decide(self, tool, allowed=None):
        return agent_sdk.evaluate_pretooluse(tool, {'count': 0}, 5, 'cap', allowed=allowed)

    def test_the_edit_tool_is_DENIED_by_default(self):
        """The default set is what every existing caller of `run_turn` gets — the planning
        chat, the rulebook scanner, anything added later. None of them asked for write
        authority and none of them may acquire it by accident."""
        self.assertFalse(self._decide(agent_sdk._EDIT_TOOL).allow)
        self.assertEqual(self._decide(agent_sdk._EDIT_TOOL).reason, 'Tool not permitted.')

    def test_it_is_allowed_only_when_the_caller_widens_the_set(self):
        self.assertTrue(
            self._decide(agent_sdk._EDIT_TOOL, allowed=agent_sdk._ALLOWED_TOOLS_WITH_EDIT).allow
        )

    def test_the_read_tools_work_in_both_sets(self):
        for tool in agent_sdk._ALLOWED_TOOLS:
            self.assertTrue(self._decide(tool).allow, tool)
            self.assertTrue(
                self._decide(tool, allowed=agent_sdk._ALLOWED_TOOLS_WITH_EDIT).allow, tool
            )

    def test_an_UNKNOWN_tool_is_denied_even_on_an_editing_turn(self):
        """Widening the set adds ONE tool, it does not relax the policy. Default-deny is what
        makes a tool the CLI grows tomorrow denied without anyone enumerating it."""
        for junk in ('Bash', 'Write', 'Edit', 'mcp__varic__rm_rf', ''):
            self.assertFalse(
                self._decide(junk, allowed=agent_sdk._ALLOWED_TOOLS_WITH_EDIT).allow, junk
            )

    def test_the_edit_tool_counts_toward_the_per_turn_cap(self):
        """An agent that edits in a loop is bounded like one that reads in a loop. The cap
        message is returned VERBATIM so the model summarises instead of retrying."""
        state = {'count': 0}
        allowed = agent_sdk._ALLOWED_TOOLS_WITH_EDIT
        for _ in range(3):
            self.assertTrue(
                agent_sdk.evaluate_pretooluse(
                    agent_sdk._EDIT_TOOL, state, 3, 'CAP HIT', allowed=allowed
                ).allow
            )
        refused = agent_sdk.evaluate_pretooluse(
            agent_sdk._EDIT_TOOL, state, 3, 'CAP HIT', allowed=allowed
        )
        self.assertFalse(refused.allow)
        self.assertEqual(refused.reason, 'CAP HIT')

    def test_a_denied_tool_does_not_burn_a_cap_slot(self):
        """Otherwise a model probing for `Bash` could exhaust the budget for the tools it IS
        allowed, and the turn would end having done nothing."""
        state = {'count': 0}
        agent_sdk.evaluate_pretooluse('Bash', state, 3, 'cap')
        agent_sdk.evaluate_pretooluse(agent_sdk._EDIT_TOOL, state, 3, 'cap')  # denied by default
        self.assertEqual(state['count'], 0)

    def test_run_turn_defaults_allow_edits_to_FALSE(self):
        """Read from the signature, because this default IS the safety property: a caller that
        does not know about `allow_edits` must get a read-only turn."""
        import inspect

        sig = inspect.signature(agent_sdk._AgentSDKRunner.run_turn)
        self.assertIs(sig.parameters['allow_edits'].default, False)
        # …and it comes AFTER every parameter that predates it, so no positional call site
        # moved. Later per-turn authority flags (get_diff's `diff_context`, slice 3) trail
        # it under the same rule, which is why this checks the tail rather than the last
        # slot: what must hold is that each new flag is opt-in and defaulted off/None.
        names = list(sig.parameters)
        self.assertGreater(names.index('allow_edits'), names.index('attachments'))
        for name in names[names.index('allow_edits') :]:
            self.assertIn(sig.parameters[name].default, (False, None), name)


class _Sandbox(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(__import__('shutil').rmtree, self.tmp, ignore_errors=True)
        self.write('src/LoginForm.tsx', LINK)

    def write(self, rel, body, binary=False):
        path = os.path.join(self.tmp, *rel.split('/'))
        os.makedirs(os.path.dirname(path), exist_ok=True)
        mode = 'wb' if binary else 'w'
        with open(path, mode) as f:
            f.write(body)
        return path

    def read(self, rel):
        with open(os.path.join(self.tmp, *rel.split('/'))) as f:
            return f.read()

    def edit(self, *a):
        return edit_file(*a, project_root=self.tmp)


class TheEditLandsTest(_Sandbox):
    def test_a_valid_edit_rewrites_the_file_and_says_so(self):
        out = self.edit('src/LoginForm.tsx', 'Forgot password', 'Trouble in login')
        self.assertTrue(out.startswith('[ok]'), out)
        self.assertIn('Trouble in login', self.read('src/LoginForm.tsx'))
        self.assertNotIn('Forgot password', self.read('src/LoginForm.tsx'))

    def test_only_the_FIRST_occurrence_semantics_never_apply_to_a_unique_match(self):
        """A unique match is replaced exactly once and the rest of the file is byte-identical
        — the property that keeps the resulting diff minimal, which is what
        `edit_from_git_diff` needs to hand the gate a usable oracle."""
        self.write('a.tsx', 'keep\nchange me\nkeep\n')
        self.edit('a.tsx', 'change me', 'changed')
        self.assertEqual(self.read('a.tsx'), 'keep\nchanged\nkeep\n')

    def test_indentation_is_preserved_byte_for_byte(self):
        self.write('a.tsx', '    <a>Forgot password</a>\n')
        self.edit('a.tsx', '<a>Forgot password</a>', '<a>Trouble in login</a>')
        self.assertEqual(self.read('a.tsx'), '    <a>Trouble in login</a>\n')

    def test_no_temp_file_is_left_behind(self):
        self.edit('src/LoginForm.tsx', 'Forgot password', 'Trouble in login')
        leftovers = [f for f in os.listdir(os.path.join(self.tmp, 'src')) if 'varic-edit' in f]
        self.assertEqual(leftovers, [])


class TheSandboxHoldsTest(_Sandbox):
    def test_a_traversing_path_is_refused_AS_A_TRAVERSAL(self):
        """Order matters: the path check runs before anything about the snippet, so an escape
        attempt is told it escaped rather than told its snippet was not found."""
        secret = os.path.join(os.path.dirname(self.tmp), 'outside.txt')
        with open(secret, 'w') as f:
            f.write('SECRET\n')
        self.addCleanup(lambda: os.path.exists(secret) and os.unlink(secret))
        out = self.edit('../outside.txt', 'SECRET', 'PWNED')
        self.assertIn('escapes the project root', out)
        with open(secret) as f:
            self.assertEqual(f.read(), 'SECRET\n', 'the file outside the root was modified')

    def test_an_absolute_path_outside_the_root_is_refused(self):
        out = self.edit('/etc/hosts', 'localhost', 'evil')
        self.assertTrue(out.startswith('[error]'), out)

    def test_a_missing_file_is_refused(self):
        self.assertIn('File not found', self.edit('nope.tsx', 'a', 'b'))

    def test_a_directory_is_refused(self):
        self.assertIn('not a file', self.edit('src', 'a', 'b'))

    def test_a_binary_file_is_refused(self):
        self.write('shot.png', b'\x89PNG\r\n\x1a\n\x00\x00binary', binary=True)
        self.assertIn('not a text file', self.edit('shot.png', 'binary', 'text'))

    def test_a_huge_file_is_refused_rather_than_rewritten(self):
        self.write('big.tsx', 'x' * (500 * 1024))
        self.assertIn('too big', self.edit('big.tsx', 'x', 'y'))

    def test_no_repo_at_all_is_an_honest_refusal(self):
        self.assertTrue(edit_file('a.tsx', 'a', 'b', project_root=None).strip())


class AmbiguityIsRefusedTest(_Sandbox):
    def test_a_snippet_appearing_TWICE_is_refused_with_the_count(self):
        """The shape that silently edits the wrong line. Naming the count is what lets the
        model widen its snippet instead of guessing again."""
        self.write('a.tsx', '<b>x</b>\n<b>x</b>\n')
        out = self.edit('a.tsx', '<b>x</b>', '<b>y</b>')
        self.assertIn('appears 2 times', out)
        self.assertEqual(self.read('a.tsx'), '<b>x</b>\n<b>x</b>\n', 'the file was modified')

    def test_a_snippet_that_is_NOT_THERE_tells_the_model_to_reread(self):
        out = self.edit('src/LoginForm.tsx', 'Forgot Password', 'x')  # wrong case
        self.assertIn('not found', out)
        self.assertIn('byte-for-byte', out)
        self.assertEqual(self.read('src/LoginForm.tsx'), LINK)

    def test_an_EMPTY_search_is_refused(self):
        """An empty search matches everywhere; `str.replace('', x)` would insert between every
        character. This is the one refusal whose absence would be catastrophic."""
        out = self.edit('src/LoginForm.tsx', '', 'x')
        self.assertIn('empty', out)
        self.assertEqual(self.read('src/LoginForm.tsx'), LINK)

    def test_a_NO_OP_edit_is_refused_rather_than_reported_as_done(self):
        """search == replace writes the same bytes and would produce an empty diff — which the
        gate reads as "nothing changed" and the user reads as a broken edit. Refuse at the
        source, where the reason is still knowable."""
        out = self.edit('src/LoginForm.tsx', 'Forgot password', 'Forgot password')
        self.assertIn('identical', out)


class EveryRefusalIsAStringTest(_Sandbox):
    def test_nothing_raises_no_matter_how_bad_the_input(self):
        """The model reads the result. An exception aborts the turn and loses the answer the
        user is waiting on — same contract `read_file` and `grep_code` already keep."""
        cases = [
            ('../../etc/passwd', 'root', 'x'),
            ('', '', ''),
            ('src/LoginForm.tsx', '', ''),
            ('\x00weird', 'a', 'b'),
            ('src/../../out.txt', 'a', 'b'),
            ('a' * 5000 + '.tsx', 'a', 'b'),
        ]
        for path, search, replace in cases:
            out = self.edit(path, search, replace)
            self.assertIsInstance(out, str, (path, search, replace))
            self.assertTrue(out.strip(), f'{path!r} produced an empty result')


if __name__ == '__main__':
    unittest.main()
