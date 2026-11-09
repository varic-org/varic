"""Colour modes, mode tones, and the scroll container.

Contrast is computed from rendered pixels rather than asserted against token values,
because the question is what a reader sees, not what the theme intended.
"""

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))  # siblings, by bare name

from _plan_fixture import (  # noqa: F401  (setUpModule IS the boot)
    _S,
    JS_EFFECTIVE_BG,
    JS_SCROLL_PARENT,
    LONG_TITLE,
    PLAN_TITLE,
    _contrast,
    _PlanTest,
    setUpModule,
)


class TestBothColorModes(_PlanTest):
    """PRIORITY 5 — computed colors in BOTH modes, and hover distinguishable from rest.

    The repo has shipped a dark-mode state where a selected row and a hovered row resolved
    to the identical grey. Nothing but a real browser reading getComputedStyle catches
    that class of defect."""

    def _card_colors(self):
        card = self.card(PLAN_TITLE)
        self.expect(card).to_be_visible(timeout=20_000)
        title = card.get_by_text(PLAN_TITLE, exact=True)
        return {
            'bg': card.evaluate('el => getComputedStyle(el).backgroundColor'),
            'effective_bg': card.evaluate(JS_EFFECTIVE_BG),
            'border': card.evaluate('el => getComputedStyle(el).borderTopColor'),
            'title_color': title.evaluate('el => getComputedStyle(el).color'),
        }

    def _hover_colors(self):
        card = self.card(PLAN_TITLE)
        card.hover()
        self.page.wait_for_timeout(250)  # the card animates bg/border over 0.15s
        return {
            'bg': card.evaluate(JS_EFFECTIVE_BG),
            'border': card.evaluate('el => getComputedStyle(el).borderTopColor'),
        }

    def test_card_is_readable_and_hover_is_distinguishable_in_both_modes(self):
        seen = {}
        for mode in ('light', 'dark'):
            self.goto_conv(_S['conv_card'])
            self.expect(self.card(PLAN_TITLE)).to_be_visible(timeout=20_000)
            self.set_color_mode(mode)
            resting = self._card_colors()
            hovered = self._hover_colors()
            seen[mode] = resting

            ratio = _contrast(resting['title_color'], resting['effective_bg'])
            print(
                f'\nplan card ({mode}): title {resting["title_color"]} on '
                f'{resting["effective_bg"]} = {ratio:.2f}:1 · '
                f'hover {hovered["bg"]} / {hovered["border"]}'
            )
            self.assertGreaterEqual(
                round(ratio, 2),
                4.5,
                f'{mode}: plan card title {resting["title_color"]} on '
                f'{resting["effective_bg"]} is {ratio:.2f}:1 — below AA (4.5:1)',
            )

            # Hover must be SEEN, not merely declared. Either the surface or the border
            # has to actually move; two greys that resolve identically are a dead affordance.
            self.assertNotEqual(
                (hovered['bg'], hovered['border']),
                (resting['effective_bg'], resting['border']),
                f'{mode}: the plan card hover state is identical to its resting state '
                f'({resting["effective_bg"]} / {resting["border"]})',
            )

        # The two modes must not resolve to the same paint — the trap this comment exists
        # for is a "dark" run that quietly rendered the light theme.
        self.assertNotEqual(
            seen['light']['effective_bg'],
            seen['dark']['effective_bg'],
            'the plan card paints identically in light and dark mode',
        )
        self.assertNotEqual(seen['light']['title_color'], seen['dark']['title_color'])

    def test_editor_chrome_is_readable_in_both_modes(self):
        for mode in ('light', 'dark'):
            self.open_pane(PLAN_TITLE, 'card')
            self.set_color_mode(mode)
            ed = self.editor()
            self.expect(ed).to_be_visible()
            fg = ed.evaluate('el => getComputedStyle(el).color')
            bg = ed.evaluate(JS_EFFECTIVE_BG)
            ratio = _contrast(fg, bg)
            print(f'\nplan editor ({mode}): source {fg} on {bg} = {ratio:.2f}:1')
            self.assertGreaterEqual(
                round(ratio, 2),
                4.5,
                f'{mode}: plan editor text {fg} on {bg} is {ratio:.2f}:1 — below AA',
            )

            # The boxless body still needs its hairline rules to be visible against the
            # canvas, or the toolbar and the actions row merge into one grey field.
            rule = self.page.locator('.w-md-editor-toolbar')
            self.expect(rule).to_be_visible()
            rule_color = rule.evaluate('el => getComputedStyle(el).borderBottomColor')
            self.assertGreater(
                _contrast(rule_color, bg),
                1.05,
                f'{mode}: the editor toolbar hairline {rule_color} is invisible on {bg}',
            )

            # A screenshot per mode, and they must not be byte-identical — the documented
            # trap where the "dark" pass silently rendered the light theme.
            out = os.path.join(_S['tmp'], f'plan-pane-{mode}.png')
            self.page.screenshot(path=out, full_page=False)
            self.assertTrue(os.path.getsize(out) > 0)
            with open(out, 'rb') as fh:
                _S.setdefault('shots', {})[mode] = fh.read()
            print(f'\nplan pane ({mode}) screenshot: {out}')
        self.assertNotEqual(
            _S['shots']['light'],
            _S['shots']['dark'],
            'the dark screenshot is byte-identical to the light one',
        )


class TestModeTonesAreToldApart(_PlanTest):
    """PRIORITY 5b — an armed Plan and an armed Review do not look the same.

    Until 2026-08-16 both modes painted the composer with the app accent, so every
    signal the armed state carries — the border, the 3px rail, the filled pill — said
    "a mode is on" and none of them said WHICH. Plan is blue and Review is orange, which
    makes the tone the second bit of information, and
    nothing in this suite checked for it: every existing assertion here is about Plan
    alone, and would pass just as happily with the two modes painted identically.

    A STREAM chat on the local plane, because it is the one context where both modes
    are armable at once — General cannot arm Review at all (see TestReviewChipRefuses),
    so it could not compare them."""

    DESKTOP = True

    def _armed_paint(self, label):
        """Arm `label` and read what the composer actually paints for it.

        The armed CHIP is located from its ✕ — whose accessible name is the only thing on
        the armed composer that names the mode — and is that ✕'s own parent, since the chip
        IS the armed control now (2026-08-16) rather than a pill rendered elsewhere.

        The rail is found by its `data-mode-rail` attribute. It used to be located by
        walking up for a >=3px left border, which stopped being true when the rail became
        an absolutely-positioned element: a border that thickens from 1px to 3px on arming
        shoves the card's whole content box 2px right, which is the reflow this round of
        work exists to eliminate. The assertion is unchanged in substance — the rail exists,
        and it is painted in the mode's own colour."""
        self.page.get_by_role('button', name=label, exact=True).click()
        x = self.page.get_by_role('button', name=f'Remove {label} mode', exact=True)
        self.expect(x).to_be_visible()
        # THE CARD ANIMATES border-color OVER 0.15s. Reading straight after the click
        # returns a point on the interpolation, not the tone — the first run of this test
        # read a grey that was exactly #E6E3DC→#3E5687 at t=0.22 and still "passed",
        # because two half-finished transitions also differ from each other. The hover
        # helper above waits for the same reason.
        self.page.wait_for_timeout(250)
        pill = x.locator('xpath=..')
        rail = self.page.locator('[data-mode-rail]')
        paint = {
            'pill_bg': pill.evaluate('el => getComputedStyle(el).backgroundColor'),
            'pill_fg': x.evaluate('el => getComputedStyle(el).color'),
            'rail': (
                rail.evaluate('el => getComputedStyle(el).backgroundColor')
                if rail.count()
                else None
            ),
        }
        x.click()  # disarm, so the next mode starts from the same place
        self.expect(x).to_have_count(0)
        return paint

    def test_plan_and_review_paint_differently_in_both_modes(self):
        seen = {}
        for scheme in ('light', 'dark'):
            self.goto_stream_conv(_S['sid_a'], _S['conv_a1'])
            self.expect(self.composer()).to_be_visible(timeout=20_000)
            self.set_color_mode(scheme)

            plan = self._armed_paint('Plan')
            review = self._armed_paint('Review')
            seen[scheme] = (plan, review)

            print(
                f'\narmed composer ({scheme}):'
                f'\n  Plan   pill {plan["pill_bg"]} fg {plan["pill_fg"]} rail {plan["rail"]}'
                f'\n  Review pill {review["pill_bg"]} fg {review["pill_fg"]} rail {review["rail"]}'
            )

            # THE POINT OF THE WHOLE CHANGE. Not "a mode is armed" — WHICH mode.
            self.assertNotEqual(
                plan['pill_bg'],
                review['pill_bg'],
                f'{scheme}: armed Plan and armed Review fill the pill with the same '
                f'colour ({plan["pill_bg"]}) — the mode is unnameable from the composer',
            )

            # The rail is the signal you see while your eyes are on the textarea, so it
            # has to carry the distinction too — not just the 24px pill that was already
            # easy to miss. Asserted as EQUAL TO THE PILL rather than merely different
            # from the other mode's: two rails can differ while neither is the mode's
            # colour at all, which is exactly what the first run of this test reported.
            for name, p in (('Plan', plan), ('Review', review)):
                self.assertIsNotNone(
                    p['rail'], f'{scheme}: the armed {name} composer has no left rail'
                )
                self.assertEqual(
                    p['rail'],
                    p['pill_bg'],
                    f'{scheme}: the armed {name} composer rail is {p["rail"]} but its '
                    f'pill is {p["pill_bg"]} — the two halves of one signal disagree',
                )

            # A solid fill is only a signal if the label on it survives. Both pills carry
            # a mode-specific `fg` precisely because one shared on-solid colour fails on
            # some of the four palette/scheme combinations.
            for name, p in (('Plan', plan), ('Review', review)):
                ratio = _contrast(p['pill_fg'], p['pill_bg'])
                print(f'  {name} pill label {p["pill_fg"]} on {p["pill_bg"]} = {ratio:.2f}:1')
                self.assertGreaterEqual(
                    round(ratio, 2),
                    4.5,
                    f'{scheme}: the {name} pill label {p["pill_fg"]} on {p["pill_bg"]} '
                    f'is {ratio:.2f}:1 — below AA (4.5:1)',
                )

        # And the tones are real per-scheme values, not one value that happens to render
        # twice: a mode tone defined only for light is the documented failure this suite
        # exists to catch, and it would satisfy every assertion above.
        for i, name in ((0, 'Plan'), (1, 'Review')):
            self.assertNotEqual(
                seen['light'][i]['pill_bg'],
                seen['dark'][i]['pill_bg'],
                f'{name} paints the same fill in light and dark — its tone is defined '
                f'for one scheme only',
            )


class TestNoNestedScrollbar(_PlanTest):
    """PRIORITY 6 — a long plan scrolls in its OWN container. The transcript never grows a
    horizontal scrollbar or a second vertical one, and the page never scrolls at all."""

    def test_long_plan_scrolls_only_inside_the_pane(self):
        expect = self.expect
        page = self.page
        self.open_pane(LONG_TITLE, 'long')

        # The seeded plan really is long enough for this to mean something, and the ONE
        # thing that scrolls is the editor's own area — inside the pane, by name.
        pane = page.get_by_label('Plan', exact=True)
        expect(pane).to_be_visible()
        overflowing = pane.evaluate("""
          el => {
            const out = []
            for (const n of el.querySelectorAll('*')) {
              const cs = getComputedStyle(n)
              const scrolls = (cs.overflowY === 'auto' || cs.overflowY === 'scroll'
                               || cs.overflowX === 'auto' || cs.overflowX === 'scroll')
              if (scrolls && (n.scrollHeight > n.clientHeight + 1 || n.scrollWidth > n.clientWidth + 1))
                out.push({ cls: String(n.className), sh: n.scrollHeight, ch: n.clientHeight,
                           sw: n.scrollWidth, cw: n.clientWidth })
            }
            return out
          }
        """)
        self.assertTrue(
            overflowing,
            'nothing in the plan pane overflows — the seeded plan is not long '
            'enough and the rest of this test would pass vacuously',
        )
        for node in overflowing:
            self.assertIn(
                'w-md-editor',
                node['cls'],
                f'something other than the editor scrolls inside the pane: {node}',
            )
            self.assertLessEqual(
                node['sw'], node['cw'] + 1, f'the editor scrolls HORIZONTALLY: {node}'
            )

        # 1. The page itself never scrolls (the shell is fixed-height, overflow-hidden).
        doc = page.evaluate(
            '() => ({ sw: document.documentElement.scrollWidth,'
            ' cw: document.documentElement.clientWidth,'
            ' sh: document.documentElement.scrollHeight,'
            ' ch: document.documentElement.clientHeight })'
        )
        self.assertLessEqual(doc['sw'], doc['cw'] + 1, f'the page scrolls horizontally: {doc}')
        self.assertLessEqual(doc['sh'], doc['ch'] + 1, f'the page scrolls vertically: {doc}')

        # 2. The plan pane's own root does not scroll — its BODY does.
        pane_m = pane.evaluate(
            'el => ({ sw: el.scrollWidth, cw: el.clientWidth,'
            ' sh: el.scrollHeight, ch: el.clientHeight })'
        )
        self.assertLessEqual(
            pane_m['sw'], pane_m['cw'] + 1, f'the plan pane scrolls horizontally: {pane_m}'
        )
        self.assertLessEqual(
            pane_m['sh'], pane_m['ch'] + 1, f'the plan pane root scrolls vertically: {pane_m}'
        )

        # 3. THE LAW: the transcript is untouched by how long the plan is. Its own
        #    scroll container (found by walking up from a message, not by a brittle
        #    selector) must gain no horizontal scrollbar.
        anchor = self.card(LONG_TITLE)
        transcript = anchor.evaluate(JS_SCROLL_PARENT)
        if transcript is not None:
            self.assertLessEqual(
                transcript['scrollW'],
                transcript['clientW'] + 1,
                f'the transcript grew a horizontal scrollbar: {transcript}',
            )

        # 4. And no THIRD scroller appeared inside the transcript between the card and the
        #    transcript's own container.
        nested = anchor.evaluate("""
          el => {
            const out = []
            for (const n of el.querySelectorAll('*')) {
              const cs = getComputedStyle(n)
              if ((cs.overflowY === 'auto' || cs.overflowY === 'scroll') && n.scrollHeight > n.clientHeight)
                out.push(n.className)
              if ((cs.overflowX === 'auto' || cs.overflowX === 'scroll') && n.scrollWidth > n.clientWidth)
                out.push(n.className)
            }
            return out
          }
        """)
        self.assertEqual(nested, [], f'the plan card contains its own scrollers: {nested}')
