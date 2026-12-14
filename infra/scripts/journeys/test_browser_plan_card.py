"""The plan card, arming, and the Build button's refusal.

What only a browser can see: one card built by two independent decoders — live from the
done frame, re-derived from the persisted fence on reload — must render the same bytes;
arming fires three signals at once and the ✕ reverses all three; and a dirty repo makes
Build aria-disabled with its reason reachable, never HTML-disabled, which would take no
focus and hide the reason from exactly the people who need it.
"""

import json
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))  # siblings, by bare name

import _browser_harness as harness  # noqa: E402
from _plan_fixture import (  # noqa: F401  (setUpModule IS the boot)
    _S,
    BUILD_DIRTY_REASON,
    DEFAULT_PLACEHOLDER,
    EDIT_TITLE,
    JS_TRANSCRIPT_TEXT,
    PLAN_MESSAGE,
    PLAN_PLACEHOLDER,
    PLAN_TITLE,
    _PlanTest,
    setUpModule,
)


class TestOneCardTwoCodePaths(_PlanTest):
    """PRIORITY 1 — the live done-frame card and the reloaded fence-decoded card are the
    same card. Two decoders (chat.py's payload, helpers.decodePlanFence) render one UI."""

    def _stub_plan_stream(self, sent):
        """Serve the SSE a successful plan turn would have produced, and record the POST
        body so the armed mode can be proven to reach the wire."""
        frames = [
            {'delta': PLAN_MESSAGE},
            {
                'done': True,
                'conversation_id': _S['conv_live'],
                'message_id': _S['msg_card'],
                'compacted': False,
                'tokens_input': 120,
                'tokens_output': 340,
                'cost_usd': 0.0,
                'model_used': 'claude-haiku-4-5-20251001',
                # chat.py _plan_from_turn's return shape, verbatim.
                'plan': {
                    'plan_id': _S['msg_card'],
                    'title': PLAN_TITLE,
                    'revision': 1,
                    'degraded': False,
                    'degraded_reason': None,
                },
            },
        ]
        body = ''.join(f'data: {json.dumps(f)}\n\n' for f in frames)

        def handler(route):
            sent.append(route.request.post_data)
            route.fulfill(status=200, content_type='text/event-stream', body=body)

        self.page.route('**/api/devtools/chat/stream/**', handler)

    def test_live_card_and_reloaded_card_are_identical(self):
        expect = self.expect
        page = self.page

        # ── LIVE: arm Plan, send, and let the stubbed done frame build the card.
        sent = []
        self._stub_plan_stream(sent)
        self.goto_stream_conv(_S['sid_a'], _S['conv_live'])
        expect(self.composer()).to_be_visible(timeout=20_000)
        self.plan_chip().click()
        expect(self.remove_plan()).to_be_visible()
        self.composer().fill('Plan the checkout refactor')
        self.composer().press('Enter')

        live_card = self.card(PLAN_TITLE)
        expect(live_card).to_be_visible(timeout=20_000)
        live_text = live_card.inner_text()
        live_label = live_card.get_attribute('aria-label')
        live_tag = live_card.evaluate('el => el.tagName')
        live_transcript = live_card.evaluate(JS_TRANSCRIPT_TEXT)

        # The armed pill is not decoration: `mode` rode the send. (Absent when unarmed is
        # asserted by the composer suite below; this is the positive half.)
        self.assertTrue(sent, 'the composer never called /chat/stream/')
        self.assertEqual(
            json.loads(sent[0]).get('mode'), 'plan', f'armed Plan did not reach the wire: {sent[0]}'
        )

        # The fence is plumbing, not prose — it must not surface in the TURN, either path.
        # Asserted on the fence's PAYLOAD, not on the string 'varic-plan': the info string
        # of a markdown fence becomes a CSS class, never rendered text, so a leaked block
        # would show up as its JSON body and a 'varic-plan' check would pass vacuously.
        self.assertNotIn('cited_files', live_transcript)

        # ── RELOAD: the same bytes, reached through the fence decoder instead.
        self.goto_conv(_S['conv_card'])
        reload_card = self.card(PLAN_TITLE)
        expect(reload_card).to_be_visible(timeout=20_000)
        reload_text = reload_card.inner_text()
        reload_transcript = reload_card.evaluate(JS_TRANSCRIPT_TEXT)

        self.assertEqual(
            live_text, reload_text, 'the live card and the reloaded card render different text'
        )
        self.assertEqual(live_label, reload_card.get_attribute('aria-label'))
        self.assertEqual(live_tag, reload_card.evaluate('el => el.tagName'))
        self.assertIn('Created plan', reload_text)
        self.assertIn(PLAN_TITLE, reload_text)
        self.assertNotIn('cited_files', reload_transcript)

        # The prose above the card is the answer MINUS the fence — same on both paths.
        # exact=True: get_by_text is substring-matched, and the chat LIST renders a preview
        # of the same message — a loose match resolves to two elements and fails for a
        # reason that has nothing to do with the product.
        expect(
            page.get_by_text('I read the checkout code and wrote a plan.', exact=True)
        ).to_be_visible()

        # And the card is live in both directions: it opens the pane on the plan it names.
        reload_card.click()
        expect(self.editor()).to_be_visible()
        expect(self.editor()).to_have_value(re.compile(r'## Current state'))


class TestArmingPlanChangesTheComposer(_PlanTest):
    """PRIORITY 2 — ONE control for one state, in ONE place, and the ✕ has a name.

    This class used to assert the opposite mechanic: arming replaced the chip with a pill
    rendered in a different container, so `plan_chip` went to count 0 and `remove_plan`
    appeared elsewhere. That was rejected — the control moved out from under the cursor
    and the composer reflowed. What those assertions PROTECTED is kept
    verbatim: the ✕'s accessible name resolves to a real pressable BUTTON, the placeholder
    swaps, and the ✕ reverses everything. What changed is where the armed state lives —
    the chip stays put and reports itself through aria-pressed, which is the toggle
    semantic the old "the chip is gone" assertion could not express."""

    def test_chip_arms_in_place_and_x_restores_all_three(self):
        expect = self.expect
        page = self.page
        self.goto_stream_conv(_S['sid_a'], _S['conv_live'])
        expect(self.composer()).to_be_visible(timeout=20_000)

        # Unarmed: the chip is there, unpressed, no ✕, default placeholder.
        expect(self.plan_chip()).to_be_visible()
        self.assertEqual(self.plan_chip().get_attribute('aria-pressed'), 'false')
        expect(self.remove_plan()).to_have_count(0)
        expect(page.get_by_placeholder(DEFAULT_PLACEHOLDER, exact=True)).to_be_visible()

        self.plan_chip().click()

        # Armed: the SAME chip, now pressed, wearing a ✕ — and the placeholder swapped.
        expect(self.remove_plan()).to_be_visible()
        expect(self.plan_chip()).to_be_visible()
        self.assertEqual(self.plan_chip().get_attribute('aria-pressed'), 'true')
        expect(page.get_by_placeholder(PLAN_PLACEHOLDER, exact=True)).to_be_visible()
        expect(page.get_by_placeholder(DEFAULT_PLACEHOLDER, exact=True)).to_have_count(0)

        # The ✕ is INSIDE the chip, not a second control somewhere else — the whole point
        # of the change. Asserted on containment rather than on coordinates, which the
        # geometry class above owns.
        self.assertTrue(
            self.plan_chip().evaluate(
                'el => el.parentElement.contains(document.querySelector('
                '"[aria-label=\'Remove Plan mode\']"))'
            ),
            'the ✕ is not part of the chip — arming rendered a control somewhere else again',
        )

        # THE NAME ON THE CONTROL. The R110 gate caught an aria-label that had landed on a
        # wrapping element, leaving the control itself unnamed to a screen reader; this
        # asserts the name resolves to the pressable element and that it IS pressable.
        x = self.remove_plan()
        self.assertEqual(x.evaluate('el => el.tagName'), 'BUTTON')
        self.assertEqual(x.evaluate('el => el.getAttribute("aria-label")'), 'Remove Plan mode')
        self.assertFalse(x.evaluate('el => el.disabled'))

        # ✕ reverses everything it turned on — and leaves the chip where it was.
        x.click()
        expect(self.remove_plan()).to_have_count(0)
        expect(self.plan_chip()).to_be_visible()
        self.assertEqual(self.plan_chip().get_attribute('aria-pressed'), 'false')
        expect(page.get_by_placeholder(DEFAULT_PLACEHOLDER, exact=True)).to_be_visible()

    def test_the_chip_body_toggles_too(self):
        """The armed chip stays under the cursor, so a second press on it must DO something.
        Under the old mechanic the chip was gone by then and this could not be asked."""
        expect = self.expect
        page = self.page
        self.goto_stream_conv(_S['sid_a'], _S['conv_live'])
        expect(self.composer()).to_be_visible(timeout=20_000)
        self.plan_chip().click()
        expect(self.remove_plan()).to_be_visible()
        self.plan_chip().click()
        expect(self.remove_plan()).to_have_count(0)
        expect(page.get_by_placeholder(DEFAULT_PLACEHOLDER, exact=True)).to_be_visible()

    def test_the_empty_state_button_arms_the_mode_it_names(self):
        """The blank screen's Plan button ARMS — it does not paste a sentence, which is all
        its four predecessors ever did. Same roster, same arming
        path as the chip, and now the same in-place treatment: pressing it arms the mode,
        which the composer's chip reports too, and BOTH controls stay exactly where they
        were. (It used to assert `plan_chip` count 0 — that was the vanishing-chip mechanic
        that was rejected; what the line protected, "the chip agrees the mode is armed",
        is now asked of aria-pressed, which can say so without the chip disappearing.)"""
        expect = self.expect
        page = self.page
        self.goto_stream_conv(_S['sid_a'], _S['conv_live'])
        expect(self.composer()).to_be_visible(timeout=20_000)
        expect(self.composer()).to_have_value('')

        self.empty_state_mode('Plan').click()
        expect(self.remove_plan()).to_be_visible()
        expect(self.plan_chip()).to_be_visible()
        self.assertEqual(self.plan_chip().get_attribute('aria-pressed'), 'true')
        expect(page.get_by_placeholder(PLAN_PLACEHOLDER, exact=True)).to_be_visible()
        # A mode never touches the draft. The starter it replaced did exactly that.
        expect(self.composer()).to_have_value('')
        self.assertEqual(self.empty_state_mode('Plan').get_attribute('aria-pressed'), 'true')
        # The blank screen grows the same ✕ affordance — one gesture taught twice. Named
        # apart from the chip's on purpose: while this screen is empty both are on it, and
        # one accessible name on two controls says nothing about which is which.
        expect(self.turn_off_mode('Plan')).to_be_visible()

        # And the blank screen's own ✕ disarms, exactly like the chip's.
        self.turn_off_mode('Plan').click()
        expect(self.remove_plan()).to_have_count(0)
        expect(self.plan_chip()).to_be_visible()
        self.assertEqual(self.empty_state_mode('Plan').get_attribute('aria-pressed'), 'false')
        expect(page.get_by_placeholder(DEFAULT_PLACEHOLDER, exact=True)).to_be_visible()

        # The button itself still toggles as well (it did before the ✕ existed).
        self.empty_state_mode('Plan').click()
        expect(self.remove_plan()).to_be_visible()
        self.empty_state_mode('Plan').click()
        expect(self.remove_plan()).to_have_count(0)
        expect(page.get_by_placeholder(DEFAULT_PLACEHOLDER, exact=True)).to_be_visible()

    def test_typed_text_survives_arming_and_disarming(self):
        """A mode never touches the draft (helpers.ts: "it never touches the draft text").
        The old prefill chips did, which is the confusion §12 retired."""
        expect = self.expect
        self.goto_stream_conv(_S['sid_a'], _S['conv_live'])
        expect(self.composer()).to_be_visible(timeout=20_000)
        self.composer().fill('half a sentence about checkout')
        self.plan_chip().click()
        expect(self.composer()).to_have_value('half a sentence about checkout')
        self.remove_plan().click()
        expect(self.composer()).to_have_value('half a sentence about checkout')


class TestArmingMovesNothing(_PlanTest):
    """THE COMPLAINT, MEASURED: arming Plan moved the chip out of its original place and
    into the chat view, shifting the screen.

    Arming used to render a SECOND element (the pill) in a DIFFERENT container, above the
    textarea, while hiding the chip in the row — one state, two representations, two
    positions. The composer grew by the pill's height, so the chip row, the card and the
    transcript above it all moved, and the control the user had just clicked was no longer
    under their cursor.

    Nothing in this suite could see that. Every existing assertion is about presence,
    names and colour — all of which a shifting layout satisfies perfectly. This measures
    geometry: five rects, before arming and after, and they must be IDENTICAL. It is the
    only assertion in the file that would fail on the old mechanic for the right reason.

    A STREAM chat is not needed, but the local plane is: Review's chip must exist so the
    NEIGHBOUR's position is under test too. A chip that grows when it arms leaves its own
    x/y alone and pushes the chip beside it — the same defect one element to the right."""

    DESKTOP = True

    JS_RECT = """
      el => {
        const r = el.getBoundingClientRect()
        return { x: Math.round(r.x), y: Math.round(r.y),
                 w: Math.round(r.width), h: Math.round(r.height) }
      }
    """

    # The chip ROW as the nearest common ancestor of the two chips — structure-independent
    # on purpose, so the measurement says nothing about how the chip is built and survives
    # the very refactor it is here to police.
    JS_CHIP_ROW = """
      ([a, b]) => {
        let n = a
        while (n && !n.contains(b)) n = n.parentElement
        const r = n.getBoundingClientRect()
        return { x: Math.round(r.x), y: Math.round(r.y),
                 w: Math.round(r.width), h: Math.round(r.height) }
      }
    """

    def _rects(self):
        page = self.page
        # The textarea's ancestors are: the bordered card, the 980px column, the composer
        # footer. Measured together because they fail differently — the card grows when
        # something is inserted inside it, the footer grows when the card does, and the
        # textarea can hold still while everything around it moves.
        ta = self.composer()
        return {
            'composer_footer': ta.locator('xpath=../../..').evaluate(self.JS_RECT),
            'composer_card': ta.locator('xpath=..').evaluate(self.JS_RECT),
            'textarea': ta.evaluate(self.JS_RECT),
            'chip_row': page.evaluate(
                self.JS_CHIP_ROW,
                [self.plan_chip().element_handle(), self.review_chip().element_handle()],
            ),
            'plan_chip': self.plan_chip().evaluate(self.JS_RECT),
            'review_chip': self.review_chip().evaluate(self.JS_RECT),
        }

    def _settled_rects(self):
        # The row also holds the model picker, which can still be settling (its label is
        # filled in once the model list loads), and the chip row is the space left over
        # beside it. Measured mid-settle, that change looked like the arming moved the row.
        # So each measure waits for two reads in a row to agree; a move the arming causes
        # holds still too, and is still caught.
        rects = self._rects()
        for _ in range(20):
            self.page.wait_for_timeout(150)
            again = self._rects()
            if again == rects:
                return rects
            rects = again
        return rects

    def _assert_same(self, before, after, when):
        for key, was in before.items():
            self.assertEqual(
                was,
                after[key],
                f'{when}: {key} moved — {was} → {after[key]}. Nothing may move uninvited.',
            )

    def test_arming_and_disarming_move_nothing_in_the_composer(self):
        expect = self.expect
        self.goto_stream_conv(_S['sid_a'], _S['conv_live'])
        expect(self.composer()).to_be_visible(timeout=20_000)
        expect(self.plan_chip()).to_be_visible()
        expect(self.review_chip()).to_be_visible()
        self.page.wait_for_timeout(400)  # let the first paint's transitions finish

        before = self._settled_rects()

        self.plan_chip().click()
        expect(self.remove_plan()).to_be_visible()
        self.page.wait_for_timeout(400)  # the card animates border-color over 0.15s
        armed = self._settled_rects()

        print('\ngeometry, unarmed → armed:')
        for key in before:
            print(f'  {key:16} {before[key]} → {armed[key]}')

        self._assert_same(before, armed, 'arming Plan')

        # And back. A control that returns to a different place is the same complaint
        # played backwards — the ✕ is pressed while the eye is already on the chip.
        self.remove_plan().click()
        expect(self.remove_plan()).to_have_count(0)
        self.page.wait_for_timeout(400)
        disarmed = self._settled_rects()
        print('\ngeometry, armed → disarmed:')
        for key in armed:
            print(f'  {key:16} {armed[key]} → {disarmed[key]}')
        self._assert_same(before, disarmed, 'disarming Plan')


class TestBuildRefusesOutLoud(_PlanTest):
    """PRIORITY 3 — Build is genuinely unavailable while dirty, and SAYS WHY to a screen
    reader. Uses its own seeded plan: this test really saves, so it must not leave another
    test's fixture edited."""

    def test_dirty_build_is_unavailable_and_states_its_reason(self):
        expect = self.expect
        page = self.page
        self.open_pane(EDIT_TITLE, 'edit')

        # Clean: Build is pressable and claims no refusal.
        build = self.build()
        expect(build).to_be_visible()
        self.assertIsNone(build.get_attribute('aria-disabled'))
        self.assertIsNone(build.get_attribute('aria-describedby'))
        expect(page.get_by_text('unsaved changes')).to_have_count(0)

        # Dirty: type into the editor.
        self.editor().click()
        self.editor().press_sequentially(' plus one more line')
        expect(page.get_by_text('unsaved changes')).to_be_visible()

        build = self.build()
        self.assertEqual(
            build.get_attribute('aria-disabled'),
            'true',
            'Build stayed activatable while the editor was dirty',
        )
        described = build.get_attribute('aria-describedby')
        self.assertTrue(
            described,
            'Build refuses with no aria-describedby — the reason is '
            'visual only, unreachable to a screen reader',
        )
        # The description must actually EXIST in the document and say the reason. A dangling
        # aria-describedby is worse than none: assistive tech announces nothing at all.
        target = page.locator(f'#{described}')
        expect(target).to_have_count(1)
        self.assertIn('Save your edits first', target.inner_text())
        self.assertEqual(build.get_attribute('title'), BUILD_DIRTY_REASON)

        # And it is genuinely inert: pressing it starts no build. force=True because
        # Playwright refuses to click an aria-disabled element — a real mouse does not,
        # which is exactly the press this asserts must do nothing.
        build.click(force=True)
        page.wait_for_timeout(400)
        expect(page.get_by_role('button', name='Extracting…')).to_have_count(0)
        expect(build).to_have_text('Extract tickets')

        # Save → Build is available again, and the refusal text is GONE from the document
        # (a stale hidden sentence would be announced on a button that no longer refuses).
        self.save().click()
        expect(page.get_by_text('Saved ✓')).to_be_visible()
        expect(page.get_by_text('unsaved changes')).to_have_count(0)
        build = self.build()
        self.assertIsNone(
            build.get_attribute('aria-disabled'), 'Build stayed refusing after a successful Save'
        )
        self.assertIsNone(build.get_attribute('aria-describedby'))
        expect(page.get_by_text(BUILD_DIRTY_REASON, exact=True)).to_have_count(0)

        # The save really landed — the server, not the pane, is the witness.
        saved = harness.api_get(
            _S['port'], f'/api/devtools/plans/{_S["msg_edit"]}/?project_id={_S["pid"]}'
        )
        self.assertIn('plus one more line', saved['content'])
        self.assertGreaterEqual(saved['revision'], 2)
