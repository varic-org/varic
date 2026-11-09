"""_ticket_tag_hints recall-scoping tag — the successor to the deleted vertical slug.

The LEADING tag decides which slice of a project's lessons a ticket recalls
(docs/private/VERTICALS_TO_KNOWLEDGE_PLAN.md D9). Precedence: the claim's computed `domain_tag`
first when present, else the stream-name slug, else the legacy agent slug. Everything
after the leading tag (word extraction, dedup, cap at 12, comma join) must be unchanged.
"""

import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))

from runner.main import _slug, _ticket_tag_hints

TICKET = {'title': 'Fix the queue race', 'what_to_do': 'Audit retries'}


class TestTagPrecedence(unittest.TestCase):
    """domain_tag > stream slug > agent slug — PR 2 Track D wiring."""

    def test_domain_tag_beats_stream_slug_and_agent_slug(self):
        hints = _ticket_tag_hints(
            'bughunter', TICKET, stream_slug='Checkout Revamp', domain_tag='frontend'
        ).split(',')
        self.assertEqual(hints[0], 'frontend')
        self.assertNotIn('checkout-revamp', hints)
        self.assertNotIn('bughunter', hints)

    def test_stream_slug_wins_when_domain_tag_absent(self):
        hints = _ticket_tag_hints(
            'bughunter', TICKET, stream_slug='Checkout Revamp', domain_tag=''
        ).split(',')
        self.assertEqual(hints[0], 'checkout-revamp')

    def test_agent_slug_is_the_last_resort(self):
        hints = _ticket_tag_hints('bughunter', TICKET, stream_slug='', domain_tag='').split(',')
        self.assertEqual(hints[0], 'bughunter')

    def test_mixed_domain_tag_is_a_legitimate_leading_tag(self):
        hints = _ticket_tag_hints(
            'bughunter', TICKET, stream_slug='Checkout', domain_tag='mixed'
        ).split(',')
        self.assertEqual(hints[0], 'mixed')

    def test_unsluggable_domain_tag_falls_through_to_the_stream(self):
        """A domain_tag that slugifies to nothing must not lead with '' — fall through."""
        hints = _ticket_tag_hints(
            'bughunter', TICKET, stream_slug='Checkout Revamp', domain_tag='!!! ---'
        ).split(',')
        self.assertEqual(hints[0], 'checkout-revamp')

    def test_domain_tag_is_slugified_like_every_other_leading_tag(self):
        hints = _ticket_tag_hints('x', {}, domain_tag='Control Panel').split(',')
        self.assertEqual(hints[0], 'control-panel')

    def test_missing_claim_fields_behave_exactly_as_today(self):
        """An older control plane sends neither field — the defaults must be byte-identical
        to passing '' for both, so recall does not change under a stale server."""
        explicit = _ticket_tag_hints('bughunter', TICKET, stream_slug='', domain_tag='')
        self.assertEqual(_ticket_tag_hints('bughunter', TICKET), explicit)
        self.assertEqual(_ticket_tag_hints('bughunter', TICKET, stream_slug=''), explicit)

    def test_cap_of_12_counts_the_domain_tag(self):
        words = ' '.join(f'word{i}xxxx' for i in range(40))
        hints = _ticket_tag_hints(
            'slug',
            {'title': words, 'what_to_do': ''},
            stream_slug='Stream Name',
            domain_tag='backend',
        ).split(',')
        self.assertEqual(len(hints), 12)
        self.assertEqual(hints[0], 'backend')


class TestTicketTagHints(unittest.TestCase):
    def test_stream_slug_leads_when_present(self):
        """A stream name supplied at the call site becomes the leading recall tag."""
        hints = _ticket_tag_hints('bughunter', TICKET, stream_slug='Checkout Revamp').split(',')
        self.assertEqual(hints[0], 'checkout-revamp')
        self.assertNotIn('bughunter', hints)  # the vertical slug is displaced, not appended
        self.assertIn('queue', hints)
        self.assertIn('retries', hints)

    def test_falls_back_to_slug_when_stream_slug_empty(self):
        """No stream name ⇒ the old agent/vertical slug still leads (behavior unchanged)."""
        explicit = _ticket_tag_hints('bughunter', TICKET, stream_slug='')
        self.assertEqual(explicit.split(',')[0], 'bughunter')
        # The default argument must be identical to passing '' — today's only call site.
        self.assertEqual(_ticket_tag_hints('bughunter', TICKET), explicit)

    def test_punctuation_only_stream_slug_falls_back(self):
        """A stream name that slugifies to nothing is not a tag — fall back, never lead with ''."""
        hints = _ticket_tag_hints('bughunter', TICKET, stream_slug='!!! ---').split(',')
        self.assertEqual(hints[0], 'bughunter')

    def test_both_empty_first_significant_word_leads(self):
        """No stream and no slug ⇒ no leading tag; the ticket words carry the whole hint."""
        hints = _ticket_tag_hints('', {'title': 'queue race', 'what_to_do': ''}).split(',')
        self.assertEqual(hints[0], 'queue')
        self.assertIn('race', hints)

    def test_stopwords_and_short_words_filtered(self):
        """len<=3 and stopword filtering is untouched by the leading-tag change."""
        out = _ticket_tag_hints(
            '', {'title': 'fix the bug', 'what_to_do': 'with this code'}, stream_slug='Payments'
        )
        self.assertEqual(out.split(','), ['payments'])

    def test_dedup_is_order_preserving(self):
        """Repeated words collapse to first occurrence, order preserved, leading tag first."""
        out = _ticket_tag_hints(
            'agent',
            {'title': 'queue queue race', 'what_to_do': 'queue handling'},
            stream_slug='Queue Work',
        )
        self.assertEqual(out.split(','), ['queue-work', 'queue', 'race', 'handling'])

    def test_capped_at_12(self):
        """The 12-tag cap counts the leading tag — a stream slug cannot widen the payload."""
        words = ' '.join(f'word{i}xxxx' for i in range(40))
        hints = _ticket_tag_hints(
            'slug', {'title': words, 'what_to_do': ''}, stream_slug='Stream Name'
        ).split(',')
        self.assertEqual(len(hints), 12)
        self.assertEqual(hints[0], 'stream-name')

    def test_no_useful_input_returns_empty_string(self):
        """Nothing to say ⇒ '' — never a bare comma, never a stray separator."""
        self.assertEqual(_ticket_tag_hints('', {}), '')
        self.assertEqual(_ticket_tag_hints('', {'title': '', 'what_to_do': ''}, stream_slug=''), '')
        self.assertEqual(_ticket_tag_hints('', {}, stream_slug='   '), '')

    def test_stream_name_with_spaces_and_punctuation_slugifies(self):
        """_slug matches the server-side slugify: lowercase, non-alnum runs → '-', stripped."""
        self.assertEqual(_slug('Checkout / Payments v2!'), 'checkout-payments-v2')
        self.assertEqual(_slug('  Trailing --- '), 'trailing')
        self.assertEqual(_slug('ALL CAPS'), 'all-caps')
        self.assertEqual(
            _ticket_tag_hints('x', {}, stream_slug='Checkout / Payments v2!'),
            'checkout-payments-v2',
        )

    def test_garbage_input_does_not_raise(self):
        """Unicode / emoji / oversized input must never raise into the run loop."""
        ticket = {'title': '日本語 🚀 !!!! ' + 'x' * 5000, 'what_to_do': '----'}
        out = _ticket_tag_hints('slug', ticket, stream_slug='流 Stream 🚀')
        self.assertIsInstance(out, str)
        self.assertLessEqual(len(out.split(',')), 12)


if __name__ == '__main__':
    unittest.main()
