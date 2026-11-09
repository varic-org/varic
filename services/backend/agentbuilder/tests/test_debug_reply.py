"""What the thread actually reads.

THE FIXTURE IS THE REAL MESSAGE. `RUN_28_DIAGNOSIS` is the text the shipped lane posted on
the first end-to-end run — a Slack mention, real sources, a real model — and it is here
verbatim because a human read it and said it was unreadable. Every assertion below is a
sentence about that specific failure, so a regression is a message a person would object to
again rather than a broken string comparison.

NO MODEL RUNS HERE, and that is honest for this module rather than a shortcut: `debug_reply`
is layout, and layout is deterministic. What the model must SAY — a short headline, one idea
per line — lives in the Postmortem skill body and is only provable by running it (the run
that produced the fixture below is the evidence, `DEBUG_LANE_PLAN.md` §16).
"""

from django.test import SimpleTestCase

from .. import debug_reply

RUN_28_DIAGNOSIS = (
    'checkout is 500ing because orders-service cannot INSERT into the orders table: the '
    'idempotency key it stores no longer fits the column. packages/idempotency/key.py:'
    'build_key returns a sha256 hexdigest (64 chars) PLUS a tenant id, a cart id, and two '
    "':' separators, giving keys of ~79-82 chars. But orders.idempotency_key is declared "
    'VARCHAR(64) NOT NULL in services/orders/schema.sql. Postgres therefore rejects every '
    'write with SQLSTATE 22001, orders-service returns 500, and cart-service propagates '
    'that 500 back out of POST /checkout.'
)

FULL = {
    'headline': 'orders INSERT fails: the idempotency key outgrew its column',
    'diagnosis': RUN_28_DIAGNOSIS,
    'confidence': 'confirmed',
    'evidence': [
        'every failing INSERT span carries sqlstate=22001, key_len 79-82 (Honeycomb)',
        '500s begin with the checkout@2026.09.09-1 rollout at 14:00 UTC (Better Stack)',
    ],
    'suspected_files': [
        'packages/idempotency/key.py (build_key: prefixed key exceeds 64 chars)',
        'services/orders/schema.sql (orders.idempotency_key VARCHAR(64) too narrow)',
    ],
    'not_reached': [],
}


class ReadableReplyTests(SimpleTestCase):
    def test_the_headline_leads_the_plain_half(self):
        first = debug_reply.report(FULL).splitlines()[0]
        self.assertEqual(first, f'*{FULL["headline"]}*')

    def test_the_two_structured_lists_finally_appear(self):
        """The output contract has always produced these. The old reply bound
        `{{ investigate.output }}` — the diagnosis and nothing else — so the evidence and
        the suspected files were computed, stored, paid for, and never shown to anyone.

        They appear in `detail` now rather than in the posted message: a channel contains
        people who do not read code, and `packages/idempotency/key.py:build_key` in the
        first message is how they learn this bot is not for them."""
        out = debug_reply.detail(FULL)
        for item in FULL['evidence'] + FULL['suspected_files']:
            self.assertIn(f'• {item}', out)

    def test_the_plain_half_names_no_file_no_span_and_no_confidence(self):
        """The whole reason there are two halves. Anything here that a reader would need
        the codebase to understand belongs behind the button instead."""
        out = debug_reply.report(FULL)
        for engineering in FULL['evidence'] + FULL['suspected_files'] + ['confirmed']:
            self.assertNotIn(engineering, out)

    def test_the_confidence_is_stated_in_the_half_that_carries_the_evidence(self):
        """It is a judgement ABOUT the evidence, so it reads where the evidence is. What
        could not be checked stays in the plain half instead (R330) — that one is a
        structural fact, and a caveat behind a button is a caveat nobody reads."""
        self.assertIn('confirmed', debug_reply.detail(FULL))
        self.assertIn(
            "Couldn't check:\n• Sentry — off",
            debug_reply.report({**FULL, 'not_reached': ['Sentry — off']}),
        )

    def test_an_empty_unreached_list_says_NOTHING(self):
        """The exact regression: the shipped body ended `Could not check: {{ ... }}`, and a
        template can only splice — so a run that reached every source posted the literal
        characters `[]` at a reader."""
        out = debug_reply.report(FULL)
        self.assertNotIn('[]', out)
        self.assertNotIn("Couldn't check", out)

    def test_an_unreachable_source_is_named_as_words_not_as_a_python_list(self):
        out = debug_reply.report({**FULL, 'not_reached': ['Sentry — turned off in Integrations']})
        self.assertIn("Couldn't check:\n• Sentry — turned off in Integrations", out)
        self.assertNotIn('[', out)
        self.assertNotIn("'", out.split("Couldn't check:")[1])

    def test_a_paragraph_is_reflowed_and_not_one_word_is_lost(self):
        """A 250-word block is unreadable in a thread whatever the instructions say, so the
        layout survives a model that ignores them. Reflowing moves newlines ONLY — the test
        compares the words, so a transform that ever dropped or reworded text fails here."""
        body = debug_reply.report(FULL).split('\n\n')[1]
        self.assertEqual(len(body.splitlines()), 4)
        self.assertEqual(body.split(), RUN_28_DIAGNOSIS.split())

    def test_prose_the_model_laid_out_itself_is_left_alone(self):
        written = 'The key outgrew the column.\n\nIt has been failing since 14:00 UTC.'
        out = debug_reply.report({'headline': 'h', 'diagnosis': written})
        self.assertIn(written, out)

    def test_the_headline_is_not_said_twice(self):
        """Both spellings of the duplicate: a model that opens its diagnosis with its own
        headline, and the fallback headline, which IS that first sentence."""
        first = RUN_28_DIAGNOSIS.split('. ')[0]
        out = debug_reply.report({**FULL, 'headline': first})
        self.assertEqual(out.count(first), 1)

    def test_a_missing_headline_is_derived_rather_than_left_blank(self):
        """The short reply binds `headline` alone. Blank there would post an empty line
        above the pull-request link, which is the same silence this lane exists to end."""
        got = debug_reply.with_report({'diagnosis': RUN_28_DIAGNOSIS, 'confidence': 'plausible'})
        self.assertTrue(got['headline'])
        self.assertLessEqual(len(got['headline']), 161)
        self.assertIn(got['headline'].rstrip('…').split(' ')[0], RUN_28_DIAGNOSIS)

    def test_a_long_list_is_capped_and_SAYS_it_was(self):
        out = debug_reply.detail({**FULL, 'evidence': [f'thing {i}' for i in range(9)]})
        self.assertIn('• …and 3 more on the run', out)
        self.assertEqual(out.count('• thing'), 6)

    def test_the_unreached_list_is_never_capped(self):
        """A cap on the honesty field would hide the one thing that outranks the model's
        own confidence."""
        out = debug_reply.report({**FULL, 'not_reached': [f'source {i}' for i in range(9)]})
        self.assertEqual(out.count('• source'), 9)

    def test_every_other_kind_of_step_is_untouched(self):
        review = {'findings': [{'title': 'x'}], 'summary': 's', 'output': 's'}
        self.assertEqual(debug_reply.with_report(review), review)
        self.assertEqual(debug_reply.with_report('not a dict'), 'not a dict')

    def test_it_never_raises_on_a_half_filled_output(self):
        for out in (
            {},
            {'headline': None},
            {'diagnosis': ''},
            {'diagnosis': 'x', 'evidence': None},
        ):
            debug_reply.report(out)
            debug_reply.detail(out)

    def test_a_step_with_no_structure_offers_no_button(self):
        """`detail` is what the reply asks before it draws the button, so an empty one is
        how a free-text step avoids offering to reveal nothing."""
        self.assertEqual(debug_reply.detail({'diagnosis': 'something broke'}), '')
