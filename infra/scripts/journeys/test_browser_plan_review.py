"""The Review chip, across the surfaces where it may and may not appear.

R145's user-facing half: the surface never offers a review it could not perform — armable
in every workstream chat (on this computer and on a cloud project alike), and not offered
at all in a General chat, which has no workstream to review.
"""

import json
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))  # siblings, by bare name

from _plan_fixture import (  # noqa: F401  (setUpModule IS the boot)
    _S,
    DEFAULT_PLACEHOLDER,
    JS_TRANSCRIPT_TEXT,
    REVIEW_PLACEHOLDER,
    REVIEW_REASON,
    _PlanTest,
    setUpModule,
)


class TestNoModeSurvivesInAGeneralChat(_PlanTest):
    """PRIORITY 4 — a General chat offers NO mode at all, and that is the whole gate.

    This class used to assert the opposite half of the same contract: that Review rendered
    HERE as a chip disabled with a reason ("open a stream chat"), reachable by keyboard and
    refusing to arm on a forced click. R418 removed the premise — Plan and Review are build
    affordances, a stream is where building happens, and General's roster is now empty — so
    there is no disabled chip left to be reachable.

    WHAT THIS COSTS, stated rather than buried: the keyboard-reachability contract for a
    present-but-unarmable chip (aria-disabled, never HTML `disabled`) no longer has a
    subject anywhere in the product, because no mode sets a `reason` today. `ModeChip.reason`
    survives in the roster for a future conditional mode; when one arrives it owes those
    assertions again, and they are not covered by anything below.

    Absence is asserted on BOTH controls — the composer chip and the blank screen's button —
    because they render the same roster twice on one screen, and a gate that only watched
    one would go green on half a regression."""

    DESKTOP = True

    def test_no_mode_chip_renders_at_all(self):
        expect = self.expect
        self.goto_conv(_S['conv_general'])
        expect(self.composer()).to_be_visible(timeout=20_000)
        # Plan is the unconditional mode everywhere a mode exists, so its ABSENCE is what
        # says the row is gone rather than merely thinned. Review's too, for the same
        # reason the pair is always asserted together.
        expect(self.plan_chip()).to_have_count(0)
        expect(self.review_chip()).to_have_count(0)
        # And no orphaned explanation: the old disabled chip's sentence must not survive
        # as text with nothing to explain.
        expect(self.page.get_by_text(REVIEW_REASON, exact=True)).to_have_count(0)

    def test_the_blank_screen_offers_no_mode_either(self):
        expect = self.expect
        self.goto_conv(_S['conv_general'])
        expect(self.composer()).to_be_visible(timeout=20_000)
        expect(self.empty_state_mode('Plan')).to_have_count(0)
        expect(self.empty_state_mode('Review')).to_have_count(0)

    def test_a_stream_still_has_both_so_this_gate_cannot_pass_vacuously(self):
        """Without this, every assertion above would pass just as happily against a build
        that lost the mode row EVERYWHERE — which is a regression, not this feature."""
        expect = self.expect
        self.goto_stream_conv(_S['sid_a'], _S['conv_a1'])
        expect(self.composer()).to_be_visible(timeout=20_000)
        expect(self.plan_chip()).to_be_visible()
        expect(self.review_chip()).to_be_visible()


class TestReviewChipInAStreamChat(_PlanTest):
    """The other half of the same contract: in a STREAM chat on the local plane, Review is
    real. Without this the disabled assertions above would pass just as happily against a
    chip that is disabled everywhere, forever — which is precisely what they used to be."""

    DESKTOP = True

    def test_review_is_armable_in_a_stream_chat(self):
        expect = self.expect
        page = self.page
        self.goto_stream_conv(_S['sid_a'], _S['conv_a1'])
        expect(self.composer()).to_be_visible(timeout=20_000)

        chip = self.review_chip()
        expect(chip).to_be_visible()
        self.assertIsNone(
            chip.get_attribute('aria-disabled'),
            'Review is still disabled in a workstream chat — the one place it can actually run',
        )
        chip.click()

        # The same signals Plan arms with, and the ✕'s accessible NAME is asserted
        # explicitly for the reason the plan tests do it: an aria-label that lands on a
        # wrapper instead of the control typechecks and names nothing to a screen reader.
        expect(page.get_by_role('button', name='Remove Review mode', exact=True)).to_be_visible()
        expect(page.get_by_placeholder(REVIEW_PLACEHOLDER, exact=True)).to_be_visible()
        # The chip STAYS — armed in place (2026-08-16). This line read `to_have_count(0)`
        # while arming replaced the chip with a pill elsewhere; it protected "the chip and
        # the armed control are never two things claiming one state", which aria-pressed on
        # the surviving chip now says directly.
        expect(chip).to_be_visible()
        self.assertEqual(chip.get_attribute('aria-pressed'), 'true')

        page.get_by_role('button', name='Remove Review mode', exact=True).click()
        expect(page.get_by_placeholder(DEFAULT_PLACEHOLDER, exact=True)).to_be_visible()
        expect(self.review_chip()).to_be_visible()
        self.assertEqual(self.review_chip().get_attribute('aria-pressed'), 'false')

    def test_leaving_the_stream_disarms_review_instead_of_stranding_it(self):
        """The mode is STICKY for the conversation, and its availability is not — so a
        Review armed in a stream must not ride into General, where the send would 400.
        This is the one state a static roster cannot represent at all."""
        expect = self.expect
        page = self.page
        self.goto_stream_conv(_S['sid_a'], _S['conv_a1'])
        expect(self.composer()).to_be_visible(timeout=20_000)
        self.review_chip().click()
        expect(page.get_by_role('button', name='Remove Review mode', exact=True)).to_be_visible()

        # The room switcher, not a fresh page load: a reload would reset the mode anyway
        # and prove nothing about the disarm. Since R407 its General entry leaves the room
        # for the CHAT PAGE, so the pane does remount — but the claim under test is the
        # user-visible one (a Review armed in a stream never rides into General), and that
        # is what is asserted below.
        page.get_by_role('button', name='Switch workstream', exact=True).click()
        page.get_by_role('menuitem', name='General', exact=True).click()
        expect(page.get_by_role('button', name='Remove Review mode')).to_have_count(0)
        # The chip it was armed on is gone too (R418: General offers no mode), so the pill
        # cannot come back by any route. Asserted instead of the composer's placeholder,
        # which used to be the stream's and is now General's own — and is EMPTY on a blank
        # General chat, where the typing hints paint over it.
        expect(self.review_chip()).to_have_count(0)


class TestReviewTurnsTerminalRow(_PlanTest):
    """What a finished review looks like — and the two ways a zero could go wrong.

    `findings: 0` must read as "nothing to fix" and must NOT offer a button that would
    draft an empty batch; a fence that did not parse must degrade to ordinary prose with
    no row at all. Both states are reached here through the RELOAD path, which is the only
    path a review has after a refresh — the done frame is gone and the fence is not."""

    DESKTOP = True

    def open_review(self, key):
        self.goto_stream_conv(_S['sid_a'], _S[f'conv_{key}'])
        self.expect(self.composer()).to_be_visible(timeout=20_000)

    def transcript_text(self):
        """The TRANSCRIPT's text, walked up from the seeded USER turn.

        Anchoring on the user bubble is not incidental. The chat LIST renders raw message
        bytes for the last ASSISTANT message, so anchoring on the answer's prose finds the
        sidebar first and the fence assertions then pass against the wrong element
        entirely — a green test proving nothing, which is the failure mode the module
        docstring already records for this file's scoping."""
        return self.page.get_by_text('Review the changes', exact=True).first.evaluate(
            JS_TRANSCRIPT_TEXT
        )

    def test_findings_are_named_and_a_REHYDRATED_row_offers_no_cta(self):
        """The summary survives a reload; the BUTTON does not.

        This test used to assert the CTA was pressable here, and that was the defect:
        every row in this class is reached through the RELOAD path, where nothing proves
        the review ever read a diff. Live, R145 demotes such a turn to prose; rebuilt
        from the fence it came back complete, so fix tickets could be drafted from a
        review of nothing (reported on PR #451). The findings are the model's own words
        and stay visible — it is the action that is withheld, with a line saying how to
        get it back."""
        expect = self.expect
        self.open_review('review_findings')
        expect(self.page.get_by_text('2 findings', exact=True)).to_be_visible()
        expect(self.page.get_by_text('Reviewed 2 files', exact=True)).to_be_visible()
        expect(self.page.get_by_role('button', name='Draft fix tickets', exact=True)).to_have_count(
            0
        )
        expect(self.page.get_by_text('Run Review again to draft fixes', exact=True)).to_be_visible()
        # The fence is plumbing for the row — it must not also sit in the answer. Asserted
        # on the fence BODY, not the tag: the tag is a markdown info string and never
        # reaches innerText, so `not in` on it would pass even unstripped.
        transcript = self.transcript_text()
        self.assertIn('drops the return value', transcript)
        self.assertNotIn('files_reviewed', transcript)
        self.assertNotIn('"findings"', transcript)

    def test_zero_findings_says_so_and_offers_no_cta(self):
        expect = self.expect
        self.open_review('review_clean')
        expect(self.page.get_by_text('Nothing to fix', exact=True)).to_be_visible()
        expect(self.page.get_by_role('button', name='Draft fix tickets')).to_have_count(0)
        self.assertNotIn('files_reviewed', self.transcript_text())

    def _live_review(self):
        """Drive a LIVE Review turn, so the row is not a rehydrated one.

        The rest of this class opens SEEDED conversations, which reach the row through
        the reload path — and a rehydrated row deliberately has no CTA now, because
        nothing there proves the review read a diff (PR #451). The duplicate-set bug
        this test exists for is a property of the LIVE row, so the live row is what it
        has to build: the done frame carries `review`, exactly as chat._review_from_turn
        emits it once R145's gate has passed.
        """
        frames = [
            {'status': 'Reading the diff…'},
            {'delta': 'Two things worth fixing.'},
            {
                'done': True,
                'conversation_id': _S['conv_review_built'],
                'message_id': 'live-review-msg',
                'compacted': False,
                'tokens_input': 10,
                'tokens_output': 10,
                'cost_usd': 0.0,
                'model_used': 'claude-haiku-4-5-20251001',
                'review': {
                    'review_id': 'live-review-msg',
                    'findings': 2,
                    'files_reviewed': ['hello.py', 'README.md'],
                },
            },
        ]
        body = ''.join(f'data: {json.dumps(f)}\n\n' for f in frames)

        # Records NOTHING: the test's `sent` list is the EXTRACTION wire, and a chat stub
        # sharing it makes the review-id assertion read the chat request instead.
        def handler(route):
            route.fulfill(status=200, content_type='text/event-stream', body=body)

        self.page.route('**/api/devtools/chat/stream/**', handler)

    def test_the_cta_is_replaced_by_what_it_did(self):
        """THE DUPLICATE-SET BUG: tickets were drafted and approved, the CTA stayed live, it was
        pressed again, and a second identical set appeared.

        The plan card already solved this — approved drafts REPLACE the button with what
        happened — and this is that, for reviews. Replaced, not disabled: a dead button is
        an invitation to the click that caused it. Only the extraction is stubbed (it is a
        model call); the tickets are really created against the backend, which is the
        half that has to hold for the row to learn its ids at all."""
        expect = self.expect
        page = self.page

        sent = []

        def handler(route):
            sent.append(route.request.post_data)
            frame = {
                'done': True,
                'tickets': [
                    {
                        'what_to_do': 'Return the value the wrapper drops',
                        'acceptance_criteria': ['hello.py returns the wrapped value'],
                        'prerequisites': [],
                        'notes': '',
                    }
                ],
            }
            route.fulfill(
                status=200, content_type='text/event-stream', body=f'data: {json.dumps(frame)}\n\n'
            )

        page.route('**/api/devtools/chat/extract-tickets/stream/**', handler)

        # LIVE, not seeded: a rehydrated row has no CTA to press (see _live_review).
        self._live_review()
        # A STREAM conversation: Review is refused in General (it reads a stream's
        # changes), so the chip is correctly disabled there.
        self.goto_stream_conv(_S['sid_a'], _S['conv_review_built'])
        expect(self.composer()).to_be_visible(timeout=20_000)
        self.review_chip().click()
        self.composer().fill('review the changes')
        self.composer().press('Enter')
        cta = page.get_by_role('button', name='Draft fix tickets', exact=True)
        expect(cta).to_be_visible()
        cta.click()

        create = page.get_by_role('button', name='Create 1 ticket', exact=True)
        expect(create).to_be_visible(timeout=20_000)
        create.click()

        # The row now says what it DID, in the plan card's grammar, and the button that
        # would draft the same fixes a second time is GONE — not greyed.
        expect(page.get_by_text(re.compile(r'^Tickets created → \S+'))).to_be_visible(
            timeout=20_000
        )
        expect(page.get_by_role('button', name='Draft fix tickets')).to_have_count(0)

        # The extract was seeded from THIS review, which is what makes the id the row keys
        # off meaningful in the first place.
        self.assertTrue(sent, 'Draft fix tickets never called /extract-tickets/stream/')
        self.assertTrue(
            json.loads(sent[0]).get('review_id'), f'the review id did not reach the wire: {sent[0]}'
        )

    def test_a_broken_fence_is_prose_and_not_a_row(self):
        expect = self.expect
        self.open_review('review_broken')
        expect(self.page.get_by_role('button', name='Draft fix tickets')).to_have_count(0)
        expect(self.page.get_by_text('Nothing to fix', exact=True)).to_have_count(0)
        transcript = self.transcript_text()
        # THE PROSE SURVIVES — that is the property that matters, and it is asserted first.
        self.assertIn('I looked at the changes.', transcript)
        # AND THE METADATA DOES NOT. This assertion was inverted on 2026-08-18.
        #
        # It used to require that an unreadable fence stay VISIBLE, on the reasoning that
        # hiding text we failed to understand is how content disappears silently. That
        # instinct is right and the rule drawn from it was too broad: a block whose info
        # string names OUR tag is not text we failed to understand — we know exactly what it
        # is and failed only to read its payload. The plan fence was moved to that rule in
        # review 2 after users were shown raw `{"title": …}` JSON; the review fence kept the
        # old rule for three more rounds, which is the same twin divergence this PR keeps
        # finding. Both tags now follow one rule, pinned per-tag in
        # `apps/frontend/test/transcript_body.test.mjs`.
        #
        # The original concern is preserved exactly where it applies: a fence carrying a
        # DIFFERENT tag stays visible (same file), and a message that was ONLY metadata
        # renders a short marker rather than vanishing — a reply must never be silently
        # un-said (R138). (PR #451 review 5)
        self.assertNotIn(
            '"findings": "two"', transcript, 'our own metadata was shown to the user as prose'
        )


# RETIRED with the local server (2026-10-06): `TestReviewChipIsAbsentOnTheCloudPlane`. It
# opened this stack WITHOUT the desktop bridge to be "the cloud plane as the SPA computes
# it". This server is only ever shown in the desktop app's own window, and a cloud project
# is not in it at all -- it opens in the hosted server's own web UI, in a second window
# (R499). What Review offers there is the hosted suite's to assert, not this stack's.
