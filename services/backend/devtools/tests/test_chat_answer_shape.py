"""THE CLOUD PLANE TELLS THE MODEL WHAT THE TRANSCRIPT CAN DRAW
(GENERAL_CHAT_SPLIT Phase 4, D3a — R411/R412).

The twin half of `orchestrator/tests/test_chat_answer_shape.py`. That suite compares the
two planes' `_ANSWER_SHAPE_RULE` byte for byte by reading this module's SOURCE — it runs in
the orchestrator gate, which has no Django. What it cannot do is prove the constant is
actually JOINED into the prompt the cloud sends: a rule defined and never appended is
identical to the local one and reaches nobody.

So this is the one assertion that needs Django, and it is the assertion the AST comparison
structurally cannot make.

Run: bash infra/scripts/backend_tests.sh devtools.tests.test_chat_answer_shape
"""

from django.test import SimpleTestCase

from ..prompts import assemble


class CloudAnswerShapeRuleTestCase(SimpleTestCase):
    def test_the_rule_reaches_the_prompt_the_cloud_actually_sends(self):
        prompt = assemble.assemble_system_prompt(project_root=None)
        self.assertIn(assemble._ANSWER_SHAPE_RULE.strip(), prompt)

    def test_the_chart_block_survives_the_join_intact(self):
        """The fence is the one part of this rule whitespace can break: the prompt is built
        with `'\\n'.join(parts)`, and a ```chart example that loses its own newlines stops
        being a copyable example."""
        prompt = assemble.assemble_system_prompt(project_root=None)
        self.assertIn('\n```chart\n{"type": "bar"', prompt)
        self.assertIn('at most 60 long', prompt)
        self.assertIn('or `"pie"` (shares of\none whole) and nothing else', prompt)
        self.assertIn('at most 6 of them and none is negative', prompt)

    def test_it_sits_below_the_read_only_rule(self):
        """Order carries meaning here. The **Files** paragraph tells the model that writing
        a file for someone to download is not the kind of write the rule above refuses — a
        sentence that reads as a contradiction if it arrives first."""
        prompt = assemble.assemble_system_prompt(project_root=None)
        self.assertLess(
            prompt.index(assemble._READ_ONLY_RULE.strip()),
            prompt.index(assemble._ANSWER_SHAPE_RULE.strip()),
        )


class CloudPlainAnswerRuleTestCase(SimpleTestCase):
    """GENERAL CHAT ANSWERS A PERSON, ON THIS PLANE TOO.

    The orchestrator suite compares the two planes' `_PLAIN_ANSWER_RULE` byte for byte by
    reading this module's SOURCE. What it cannot prove is that the constant is JOINED into
    the prompt the cloud sends, and — the part that would actually regress silently — that
    both cloud routes DECIDE the flag from the conversation's stream. A route that never
    passes `general=` leaves the rule defined and reaching nobody."""

    def test_a_general_prompt_carries_it_and_a_stream_prompt_does_not(self):
        general = assemble.assemble_system_prompt(project_root=None, general=True)
        stream = assemble.assemble_system_prompt(project_root=None, general=False)
        self.assertIn(assemble._PLAIN_ANSWER_RULE.strip(), general)
        self.assertNotIn(assemble._PLAIN_ANSWER_RULE.strip(), stream)

    def test_the_default_is_the_stream_shaped_prompt(self):
        prompt = assemble.assemble_system_prompt(project_root=None)
        self.assertNotIn(assemble._PLAIN_ANSWER_RULE.strip(), prompt)

    def test_it_is_the_last_word_and_sits_below_the_other_two_rules(self):
        prompt = assemble.assemble_system_prompt(project_root=None, general=True)
        self.assertTrue(prompt.rstrip().endswith(assemble._PLAIN_ANSWER_RULE.strip()))
        self.assertLess(
            prompt.index(assemble._ANSWER_SHAPE_RULE.strip()),
            prompt.index(assemble._PLAIN_ANSWER_RULE.strip()),
        )

    def test_the_plan_rule_it_must_not_fight_is_still_stated_in_full(self):
        """`_tool_instructions()` says to name the file, the function or class and the line
        range. Correct for a CHANGE being described, and untouched by this — the new rule
        names it and says where it applies instead of overriding it."""
        prompt = assemble.assemble_system_prompt(project_root=None, general=True)
        self.assertIn('name the file, the function or class, the line range', prompt)

    def test_the_cloud_route_decides_the_flag_from_the_conversations_stream(self):
        """Not from the request's `stream_id`: an existing conversation's own stream wins,
        exactly as `_resolve_stream_or_409` stamped it — the cloud twin of the orchestrator's
        `send_stream_id` rule. Read as source because proving it through the route would mean
        standing up an Anthropic client."""
        import os

        here = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        for name in ('api/chat_stream.py',):
            with self.subTest(route=name):
                with open(os.path.join(here, name)) as fh:
                    src = fh.read()
                self.assertIn('general=conversation.stream_id is None', src)
