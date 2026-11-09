"""A typed OpenAI id (`openai/<id>`, R602) reaches `codex exec -m` as OpenAI's own id.

Run: cd services && python3 -m pytest llm_core/harnesses/codex/tests/test_typed_model_id.py -q
"""

import unittest

from llm_core.harnesses.codex.runner import CodexRunner
from llm_core.harnesses.codex.tests.codex_runner_harness import (
    FakePopen,
    FakeProject,
    fixture,
    patched,
)


class TypedIdReachesCodexBare(unittest.TestCase):
    def test_the_prefix_is_never_sent(self):
        with patched(fixture('tool_free_completion.jsonl')):
            CodexRunner(FakeProject()).run_completion('p', 's', 'openai/gpt-5.7')
        argv = FakePopen.last.argv
        self.assertEqual(argv[argv.index('-m') + 1], 'gpt-5.7')


if __name__ == '__main__':
    unittest.main()
