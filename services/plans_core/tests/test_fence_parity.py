"""The PYTHON half of the cross-language fence pin. Its twin is
`apps/frontend/test/fence_parity.test.mjs`, and both assert against ONE corpus:
`services/plans_core/fence_corpus.json`.

WHY A SHARED CORPUS AND NOT TWO SUITES. The fence protocol is implemented twice — here for
the server ("this turn produced a plan", and what goes in the plan document) and in
TypeScript for the client ("render a card", "hide the fence from the transcript"). Both read
the SAME assistant-message bytes, so a disagreement means the two ends believe different
things about one message. That has already produced two user-visible bugs on this branch:
the ghost card (client decoded a fence the server refused) and the raw JSON (client failed
to strip a fence the server wrote). Neither side's own suite could catch either, because
each fed its own parser its own inputs and asked only whether THAT parser was self-consistent.

Building this corpus immediately found EIGHT disagreements, all of the second kind: for any
fence whose payload failed to decode — malformed JSON, no title, empty body, two fences,
unterminated — the client left the whole block visible while the server removed it. The
client's rule was "strip only when it decoded", on the reasoning that hiding text we failed
to understand is how content disappears silently. Right instinct, too broad a rule: a block
whose info string names OUR tag is not text we failed to understand. The client was aligned
to the server, and the concern preserved where it applies — a DIFFERENT tag stays visible.
"""

import json
import os
import unittest

import plans_core

CORPUS = os.path.join(
    os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))),
    'plans_core',
    'fence_corpus.json',
)


def _cases():
    with open(CORPUS) as f:
        return json.load(f)['cases']


class FenceCorpusTest(unittest.TestCase):
    def test_the_corpus_is_reachable_and_not_empty(self):
        """Guard the guard: a corpus that fails to load would make every case below pass
        vacuously — the exact shape this file exists to prevent elsewhere."""
        self.assertGreaterEqual(len(_cases()), 10)

    def test_every_case_decodes_as_the_corpus_says(self):
        for case in _cases():
            with self.subTest(case=case['name']):
                meta, reason = plans_core.parse_plan_fence(case['input'])
                self.assertEqual(
                    meta is not None,
                    case['decodes'],
                    f'{case["name"]}: {case["why"]} (reason={reason})',
                )
                if case['decodes']:
                    self.assertEqual(meta['title'], case['title'])
                    if 'cited_files' in case:
                        self.assertEqual(meta['cited_files'], case['cited_files'])

    def test_every_case_renders_the_body_the_corpus_says(self):
        """The half that drifted. `body` is what the USER reads once the metadata block is
        removed — the client must produce the identical string."""
        for case in _cases():
            with self.subTest(case=case['name']):
                self.assertEqual(
                    plans_core.plan_body(case['input']),
                    case['body'],
                    f'{case["name"]}: {case["why"]}',
                )


if __name__ == '__main__':  # pragma: no cover
    unittest.main()
