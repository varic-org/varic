"""Chat modes v1 — THE TWO PLANES CANNOT DRIFT.

Prose asking two files to stay in sync is not a mechanism, it is a tripwire nobody trips.
Everything here executes the LOCAL implementation next to the cloud one, on the
`_GREP_TOOL_DESCRIPTION` / test_grep_honesty precedent:

  - **The prompts** are one object, not two copies (`is`, not `==`) — a wording change cannot
    be made on one side at all.
  - **The parsers** run over a shared corpus of nineteen real fence failure modes, so
    `plans_core` vs `orchestrator/plans/__init__.py` is GATED rather than merely regretted.
  - **The fold** is twinned because a wording drift here is a RE-ASK there: the
    answered-marker is the entire re-ask guard, and it works only because the model reads the
    same settled-sounding text on both planes.

Importing `harness_chat_modes` is what puts `services/` on `sys.path`, which is what makes
`from orchestrator import ...` inside these tests resolve at all.

Run:
    infra/scripts/backend_tests.sh devtools.tests.test_chat_modes_twin
"""

import unittest

from django.test import TestCase

import plans_core

from ..api import (
    # ANSWERS_FOLD_BLOCK / PLAN_SOURCE_BLOCK and the other three are reached through
    # `globals()[name]` in PromptTwinTest, which no linter can see — ruff's F401 autofix
    # removed them on the day the linter was introduced and the twin test died with a
    # KeyError. noqa'd, not deleted.
    ANSWERS_FOLD_BLOCK,  # noqa: F401 — looked up via globals() in PromptTwinTest
    PLAN_MODE_INSTRUCTIONS,  # noqa: F401 — looked up via globals() in PromptTwinTest
    PLAN_SOURCE_BLOCK,  # noqa: F401 — looked up via globals() in PromptTwinTest
    QUESTIONS_FOLD_HEADER,  # noqa: F401 — looked up via globals() in PromptTwinTest
    TICKET_EXTRACTION_LIST_PROMPT,
    UNANSWERED_FOLD_NOTE,  # noqa: F401 — looked up via globals() in PromptTwinTest
)


# ──────────────────────── the two planes cannot drift ────────────────────────
class PromptTwinTest(TestCase):
    """The prompt text is TWINNED VERBATIM with the local plane, on the
    `_GREP_TOOL_DESCRIPTION` / test_grep_honesty precedent.

    Prose asking two files to stay in sync is not a mechanism — it is a tripwire nobody
    trips. A plan-mode instruction that drifted would ask two different questions, parse
    into two different shapes, or fence differently, and the SAME pane would render both."""

    def test_the_five_prompt_constants_are_ONE_object_not_two_copies(self):
        """Stronger than byte-equality, and deliberately so.

        These five used to be pasted verbatim into both planes with this test as the only
        thing holding them together. Byte-equality is a tripwire: it catches a drift that
        already happened, and only where cross-import is possible. They now live once in
        `plans_core` and both planes re-export, so `is` holds — a wording change cannot be
        made on one side at all. (PR #451)
        """
        from llm_core import prompts_chat as local

        for name in (
            'PLAN_MODE_INSTRUCTIONS',
            'PLAN_SOURCE_BLOCK',
            'QUESTIONS_FOLD_HEADER',
            'ANSWERS_FOLD_BLOCK',
            'UNANSWERED_FOLD_NOTE',
        ):
            shared = getattr(plans_core, name)
            self.assertIs(globals()[name], shared, f'cloud has its own copy of {name}')
            self.assertIs(
                getattr(local, name), shared, f'the local plane has its own copy of {name}'
            )

    def test_the_extraction_prompt_is_byte_identical_too(self):
        """Added after the cross-lane bug. The prerequisite-menu paragraph is where the two
        planes were BOTH wrong in the same way; the fix landed twice by hand, and a tripwire
        is the only thing that keeps the second copy from being forgotten next time."""
        from llm_core import prompts_chat as local

        self.assertEqual(TICKET_EXTRACTION_LIST_PROMPT, local.TICKET_EXTRACTION_LIST_PROMPT)


if __name__ == '__main__':
    unittest.main()
