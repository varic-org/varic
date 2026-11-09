"""A plan that is degraded, conflicted, or already finished.

A plan that could not be parsed says so in words instead of rendering an empty card, a
conflict names who changed what, and the done frame moves nothing already on screen.
"""

import json
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))  # siblings, by bare name

import _browser_harness as harness  # noqa: E402
from _plan_fixture import (  # noqa: F401  (setUpModule IS the boot)
    _S,
    CONFLICT_CASES,
    CONFLICT_TITLE,
    DEGRADED_TITLE,
    DEGRADED_TOKENS,
    PLAN_TITLE,
    THEIR_BYTES,
    _json_route,
    _PlanTest,
    setUpModule,
)


class TestADegradedPlanExplainsItselfInWords(_PlanTest):
    """PRIORITY 7 — the warning row is a SENTENCE, never plans.py's machine token.

    `degraded_reason` is deliberately machine-readable (`file_missing`, `write_failed`, …)
    and web.py passes it through verbatim; the pane rendered it as if it were prose, so a
    user who deleted their plan file was told, in full, `file_missing`. Only a browser
    catches this: the type is `string`, the token IS a string, and every unit test on both
    planes asserts the token — correctly — at the API boundary.

    Two halves, and both are needed. The REAL half deletes a real file and drives the real
    read, which is what proves the pane is reading `degraded_reason` at all. The STUBBED
    half then walks every token the server can send, including one it cannot, because the
    real half can only ever produce one of the five and a map with four holes in it would
    pass it."""

    def pane_text(self):
        pane = self.page.get_by_label('Plan', exact=True)
        self.expect(pane).to_be_visible()
        return pane.inner_text()

    def warning_row(self):
        return self.page.locator('[data-degraded-reason]')

    def assert_reads_as_prose(self, token):
        """A sentence, and provably not the token — including tokens this list forgot."""
        row = self.warning_row()
        self.expect(row).to_be_visible()
        said = row.inner_text().strip()
        for machine in DEGRADED_TOKENS:
            self.assertNotIn(
                machine,
                said,
                f'the pane printed the machine token {machine!r} at the user: {said!r}',
            )
        self.assertNotIn(
            token, said, f'the pane printed the machine token {token!r} at the user: {said!r}'
        )
        # Belt and braces for a token nobody listed: prose has words and ends a sentence.
        self.assertGreaterEqual(len(said.split()), 8, f'not a sentence: {said!r}')
        self.assertTrue(said.endswith('.'), f'not a sentence: {said!r}')
        # The token itself is not LOST — it stays reachable for a bug report.
        self.assertEqual(row.get_attribute('data-degraded-reason'), token)
        return said

    # RETIRED with the local server (2026-10-06): `test_a_deleted_plan_file_is_explained_
    # not_named` -- make a plan, `rm` its file in the repository, reopen the pane. A plan is
    # a row in the app's database now and nothing is written into the folder (`path` is
    # always null, `degraded` always false: `devtools/plans.py`), so there is no file to
    # delete and no real read that can degrade. The pane's sentences for every token are
    # still walked below, against a stubbed read.

    def test_every_reason_the_server_can_send_reads_as_a_sentence(self):
        """Each token, plus one the frontend has never heard of.

        The unknown token is the assertion that matters most over time: a lookup that fell
        through to the raw value would satisfy all five known cases and reintroduce exactly
        this bug the day plans.py grows a sixth reason."""
        plan = harness.api_get(
            _S['port'], f'/api/devtools/plans/{_S["msg_card"]}/?project_id={_S["pid"]}'
        )

        for token in (*DEGRADED_TOKENS, 'some_reason_shipped_after_this_test'):
            self.page.route(
                f'**/api/devtools/plans/{_S["msg_card"]}/**',
                _json_route({**plan, 'degraded': True, 'degraded_reason': token}),
            )
            self.open_pane(PLAN_TITLE, 'card')
            said = self.assert_reads_as_prose(token)
            print(f'\ndegraded ({token}): {said}')
            self.page.unroute(f'**/api/devtools/plans/{_S["msg_card"]}/**')

        # The clean plane still reads clean: cloud sends degraded=false/null and the row
        # must be ABSENT, not a fallback sentence about a repo that plane does not have.
        self.open_pane(PLAN_TITLE, 'card')
        self.expect(self.warning_row()).to_have_count(0)
        self.assertNotIn('isn’t saved into your repo', self.pane_text())


class TestAConflictSaysWhoAndWhatHappened(_PlanTest):
    """PRIORITY 8 — the 409 renders the SERVER's sentence, and the heading tells the three
    causes apart.

    The pane used to `setConflict(current); return` before ever reading the body's `error`,
    so the sentence the server wrote was parsed and dropped — and every conflict, on both
    planes, was headed "This plan changed outside the app". On cloud that erases the
    teammate's NAME, which is R144's must-pass verbatim: *your Save is refused, and the
    refusal names them*. On local it flattens two different events — your own second window
    (`stale_revision`) and your own editor (`external_edit`) — into one wrong sentence.

    Stubbed at the browser edge, like the live done frame above: producing a real cloud
    teammate would need a second authenticated user on a plane this harness does not run,
    and the bodies asserted here are copied byte-for-byte from the two routes that send
    them (web.py's HTTPException details, api.py's `Plan changed by {who}` branch)."""

    def stub_409(self, case):
        """Answer the pane's Save with one plane's real 409 body."""
        detail = {
            'error': case['error'],
            'reason': case['reason'],
            'plan': {
                'message_id': _S['msg_conflict'],
                'title': CONFLICT_TITLE,
                'content': THEIR_BYTES,
                'revision': 9,
                'path': None,
                'degraded': False,
                'degraded_reason': None,
                'built': False,
                'updated_by': case['updated_by'],
            },
        }

        def handler(route):
            if route.request.method != 'PUT':
                return route.fallback()
            route.fulfill(
                status=409, content_type='application/json', body=json.dumps({'detail': detail})
            )

        self.page.route(f'**/api/devtools/plans/{_S["msg_conflict"]}/**', handler)

    def press_save_into_a_conflict(self, case):
        self.stub_409(case)
        self.open_pane(CONFLICT_TITLE, 'conflict')
        self.editor().click()
        self.editor().press_sequentially(' my own sentence')
        self.expect(self.page.get_by_text('unsaved changes')).to_be_visible()
        self.save().click()
        alert = self.page.get_by_role('alert')
        self.expect(alert).to_be_visible()
        return alert

    def test_each_cause_is_named_truthfully_and_in_the_servers_words(self):
        for key, case in CONFLICT_CASES.items():
            with self.subTest(cause=key):
                alert = self.press_save_into_a_conflict(case)
                said = alert.inner_text()
                print(f'\nconflict ({key}): {said}')

                # 1. THE HEADING tells this cause apart from the other two.
                self.assertIn(
                    case['heading'], said, f'{key}: the pane headed the conflict wrongly — {said!r}'
                )
                for other in CONFLICT_CASES.values():
                    if other['heading'] != case['heading']:
                        self.assertNotIn(
                            other['heading'],
                            said,
                            f'{key}: the pane also claimed {other["heading"]!r}',
                        )

                # 2. THE SERVER'S SENTENCE, rendered rather than discarded. On the cloud row
                #    this is the only place the teammate's name exists at all.
                self.assertIn(
                    case['error'], said, f'{key}: the server sentence was dropped — {said!r}'
                )
                if case['updated_by']:
                    self.assertIn(
                        case['updated_by'], said, 'the refusal does not name the teammate (R144)'
                    )

                # 3. Nothing was taken from the user while this is on screen.
                self.assertIn('nothing was lost', said)
                self.expect(self.editor()).to_have_value(re.compile(r'my own sentence'))

                # 4. THE ORDER IS THE SAFETY. "Copy my edits" must precede the destructive
                #    "Load the newer version" — asserted on document order, not on presence,
                #    because both buttons exist either way round.
                copy_at = said.index('Copy my edits')
                load_at = said.index('Load the newer version')
                self.assertLess(
                    copy_at, load_at, f'{key}: the destructive action comes first — {said!r}'
                )
                self.assertIn('Keep editing', said)

                self.page.unroute(f'**/api/devtools/plans/{_S["msg_conflict"]}/**')

    def test_loading_the_newer_version_really_loads_the_409s_bytes(self):
        """The recovery move is the whole reason the 409 ships the current bytes — and it
        reads them out of the SAME wrapper the sentence comes from, so a parser that
        regressed to the unwrapped shape would leave this button inert."""
        expect = self.expect
        self.press_save_into_a_conflict(CONFLICT_CASES['external_edit'])
        self.page.get_by_role('button', name='Load the newer version', exact=True).click()
        expect(self.editor()).to_have_value(THEIR_BYTES)
        expect(self.page.get_by_role('alert')).to_have_count(0)
        # Their bytes are now the base: adopting them is not an unsaved edit of our own.
        expect(self.page.get_by_text('unsaved changes')).to_have_count(0)
        self.page.unroute(f'**/api/devtools/plans/{_S["msg_conflict"]}/**')

    def test_keep_editing_dismisses_without_touching_the_draft(self):
        expect = self.expect
        self.press_save_into_a_conflict(CONFLICT_CASES['teammate'])
        self.page.get_by_role('button', name='Keep editing', exact=True).click()
        expect(self.page.get_by_role('alert')).to_have_count(0)
        expect(self.editor()).to_have_value(re.compile(r'my own sentence'))
        expect(self.page.get_by_text('unsaved changes')).to_be_visible()
        self.page.unroute(f'**/api/devtools/plans/{_S["msg_conflict"]}/**')


class TestTheDoneFrameMovesNothing(_PlanTest):
    """R138's two ungated claims, which is how a stale shard survived a blessing.

    R138 v5 asserted that the turn AUTO-COLLAPSES on the done frame and that each detail
    panel has a copy control. The trace does neither, on purpose — the done moment must
    move NOTHING the user is reading (`TurnTrace.tsx`, which still
    owns the phase state), and the detail text stays selectable instead of gaining a button
    (`StepDetailPanel`, in `TraceRows.tsx` since the TurnTrace split). Nothing tested either claim, so the shard drifted
    from the product for two versions and was blessed anyway (review-sweep, PR #451).

    WHY A FETCH SHIM AND NOT `route.fulfill`. The rest of this file stubs the SSE with one
    fulfilled body, which is fine for tests about what the DONE frame produces. It cannot test
    this: a single body arrives as a single chunk, every frame dispatches in one React batch,
    and the trace first renders already `done` — the POST-HOC path, which legitimately starts
    collapsed. The claim under test is about a LIVE turn, so the frames have to arrive apart
    in time. The shim fakes the SERVER (a real stream, delivered slowly); the component under
    test is the real one, untouched.
    """

    FRAMES = [
        {'status': 'Searching for checkout…'},
        {
            'status': 'Found 12 matches (0.3s)',
            'kind': 'result',
            'tool': 'grep_code',
            'detail': 'src/checkout.ts:12: total()\nsrc/cart.ts:44: checkout()',
        },
        {'status': 'Reading checkout.ts…'},
        {
            'status': 'Read checkout.ts (120 lines)',
            'kind': 'result',
            'tool': 'read_file',
            'detail': 'checkout.ts — 120 lines, not truncated',
        },
        {'delta': 'Checkout totals are computed in `total()`.'},
    ]

    def _stream(self, gap_ms=180):
        """Install a fetch shim that streams the frames with real gaps, then the done frame."""
        done = {
            'done': True,
            'conversation_id': _S['conv_live'],
            'message_id': _S['msg_card'],
            'compacted': False,
            'tokens_input': 90,
            'tokens_output': 40,
            'cost_usd': 0.0,
            'model_used': 'claude-haiku-4-5-20251001',
        }
        payload = json.dumps([*self.FRAMES, done])
        self.page.add_init_script(
            'window.__varicFrames = ' + payload + ';\n'
            'window.__varicGap = ' + str(gap_ms) + ';\n'
            '(() => {\n'
            '  const orig = window.fetch;\n'
            '  window.fetch = (input, init) => {\n'
            '    const url = String((input && input.url) || input || "");\n'
            '    if (!url.includes("/api/devtools/chat/stream/")) return orig(input, init);\n'
            '    const enc = new TextEncoder();\n'
            '    const frames = window.__varicFrames.slice();\n'
            '    const body = new ReadableStream({\n'
            '      start(c) {\n'
            '        let i = 0;\n'
            '        const push = () => {\n'
            '          if (i >= frames.length) { c.close(); return; }\n'
            '          c.enqueue(enc.encode("data: " + JSON.stringify(frames[i++]) + "\\n\\n"));\n'
            '          setTimeout(push, window.__varicGap);\n'
            '        };\n'
            '        setTimeout(push, window.__varicGap);\n'
            '      },\n'
            '    });\n'
            '    return Promise.resolve(new Response(body, {status: 200,\n'
            '      headers: {"Content-Type": "text/event-stream"}}));\n'
            '  };\n'
            '})();'
        )

    def trace_header(self):
        return self.page.get_by_role('button', name=re.compile(r'(hide|show) the trace'))

    def _send(self):
        self.goto_stream_conv(_S['sid_a'], _S['conv_live'])
        self.expect(self.composer()).to_be_visible(timeout=20_000)
        # No wait for the chat's (empty) history: the composer renders before it arrives, and
        # an Enter pressed in that gap is held and sent when it does, never dropped.
        self.composer().fill('where are checkout totals computed?')
        self.composer().press('Enter')

    def test_the_done_frame_leaves_the_trace_expanded(self):
        """THE REGRESSION R138 v5 would have demanded. Revert TurnTrace to collapse on done
        and this fails; the shard as blessed would have called that a fix."""
        expect = self.expect
        self._stream()
        self._send()

        # Mid-stream: the trace is expanded and its steps are on screen.
        # THE STEP ROW, not "any text that reads like it". This fixture's narration text
        # is identical to a step label, and once the done frame lands the expanded trace
        # renders BOTH — the step's <span title=…> and the narration <p> — so a bare
        # get_by_text hit two elements and Playwright's strict mode failed the assertion.
        # It passed locally and failed in CI for ~20 hours purely on timing: CI reached the
        # assertion after the done frame, this laptop reached it before. The two sibling
        # assertions below already locate this row by role. (PR #451, CI-only failure)
        first_step = self.page.get_by_role('button', name='Found 12 matches (0.3s)')
        expect(first_step).to_be_visible(timeout=20_000)
        header = self.trace_header()
        self.assertEqual(
            header.get_attribute('aria-expanded'), 'true', 'a live turn must render expanded'
        )

        # The done frame lands (the answer text is its proof).
        expect(self.page.get_by_text('Checkout totals are computed in')).to_be_visible(
            timeout=20_000
        )
        self.page.wait_for_timeout(400)  # let any collapse animation it might do finish

        self.assertEqual(
            self.trace_header().get_attribute('aria-expanded'),
            'true',
            'the done frame collapsed the trace — R138 v6 says it must change '
            'the trace state NOT AT ALL',
        )
        expect(first_step).to_be_visible()

    def test_an_open_detail_panel_survives_the_done_frame(self):
        expect = self.expect
        self._stream()
        self._send()

        row = self.page.get_by_role('button', name=re.compile('Found 12 matches'))
        expect(row).to_be_visible(timeout=20_000)
        row.click()
        expect(self.page.get_by_text('src/checkout.ts:12: total()')).to_be_visible()

        expect(self.page.get_by_text('Checkout totals are computed in')).to_be_visible(
            timeout=20_000
        )
        self.page.wait_for_timeout(400)
        expect(self.page.get_by_text('src/checkout.ts:12: total()')).to_be_visible()
        self.assertEqual(
            row.get_attribute('aria-expanded'),
            'true',
            'the done frame closed a panel the user had opened',
        )

    def test_a_detail_panel_has_no_copy_control(self):
        """R138 v5 promised copy here. The decision was selectable text instead, so a copy
        button appearing is a REGRESSION against a decision, not a missing feature."""
        expect = self.expect
        self._stream()
        self._send()

        row = self.page.get_by_role('button', name=re.compile('Found 12 matches'))
        expect(row).to_be_visible(timeout=20_000)
        row.click()
        panel_text = self.page.get_by_text('src/checkout.ts:12: total()')
        expect(panel_text).to_be_visible()

        expect(self.page.get_by_role('button', name=re.compile('copy', re.I))).to_have_count(0)
        # And no nested scroller: the trace scrolls with the page, never inside itself.
        overflow = panel_text.evaluate(
            '(el) => getComputedStyle(el.closest("[id]") || el).overflowY'
        )
        self.assertIn(
            overflow,
            ('visible', 'clip', ''),
            f'the detail panel grew its own scroller (overflow-y: {overflow})',
        )
