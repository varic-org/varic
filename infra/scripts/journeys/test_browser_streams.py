"""Real-BROWSER gate for the Streams-UX-redesign requirements (R20-R23).

Boots the REAL local stack ONCE per module — the backend's desktop profile serving the
BUILT web frontend same-origin (exactly how the desktop app works), against a
throwaway fixture repo + seeded SQLite — then drives headless Chromium via
Playwright and asserts the blessed shard clauses MECHANICALLY:

  R20  Streams page of stream cards; card click -> the stream's latest chat; deep
       links; unknown ?tab= -> the landing; shipped stream read-only.
       AMENDED 2026-09-24 (General-chat/Streams split, R407): the cards moved off the
       landing onto their own rail item, so the address that carries them is
       ?tab=streams and the landing is the Chat page. Every clause about the cards
       themselves is unchanged — only where you reach them moved.
  R21  A submit from a FRESH chat -> a NEW General conversation each time (asserted
       via the API), typed message rendered, thread never silently empty on failure.
       AMENDED 2026-09-24: the omnibox was the Streams landing's composer and left
       with it; the same guarantee now rides the Chat page's own composer, reached by
       "＋ New chat". COVERAGE LOST with the surface, deliberately: the pinned-chip
       row and its "All chats (N)" counter were part of that landing and have no
       successor — pinned chats surface in the Chat page's sidebar instead, which is
       R23's clause, asserted there.
  R22  RETIRED with the preview feature (2026-09-20). The handover mechanic it
       described survives for the PLAN pane and needs a successor shard, which is out
       of scope for this change (docs/PREVIEW_REMOVAL_PLAN.md §6).
       (was: panel -> chat pill ▾ +
       "New chat" in the room bar; pill switch restores the panel — preview was
       per-conversation); narrow (<1200px content) -> docked composer + "Show chat".
  R23  Pin/unpin from the panel AND the pill menu, in General AND a stream;
       persists server-side across reload; pinned General chats surface first on the
       Chat page (the Home chip row they used to ride went with the omnibox, R21).

No LLM runs in this stack: the server gets HOME=<tmp> and an empty environment, and
`claude` on its PATH is the desktop e2e's protocol stub. A message that says
STUB-AUTHFAIL ends the turn the way the vendor refusing the credential does — which is
exactly what R21's never-a-silent-empty-thread clause needs (BUG-1 guard). Clauses that
NEED a live streaming reply or a real rendered preview picture stay manual and
are marked with comments at the assertion site.

Run standalone (deps: the backend's requirements + playwright + `playwright install
chromium` + a built apps/frontend/dist):

    python -m unittest \
        infra.scripts.journeys.test_browser_streams -v
"""

import os
import re
import sys
import time
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))  # siblings, by bare name

import _browser_harness as harness  # noqa: E402

REPO_ROOT = harness.REPO_ROOT
PYEXE = harness.PYEXE
DIST = harness.DIST

# Module fixtures (setUpModule boots everything once; ~seconds, not per-test).
_S = {}


def _api(path):
    return harness.api_get(_S['port'], path)


def _general_convs():
    return _api(f'/api/devtools/conversations/?project_id={_S["pid"]}')


def setUpModule():
    # This is a GATE: missing deps must go RED with a hint, never silently skip.
    harness.require_browser_deps()
    from playwright.sync_api import sync_playwright

    # Boot the real stack (fixture repo + seeded SQLite + the backend serving
    # the built SPA). Seeding/env details live in _browser_harness.boot_stack.
    _S.update(harness.boot_stack())

    # Headless Chromium, one browser for the module; a fresh page per test.
    _S['pw'] = sync_playwright().start()
    _S['browser'] = _S['pw'].chromium.launch(headless=True)


def tearDownModule():
    for key, closer in (('browser', lambda b: b.close()), ('pw', lambda p: p.stop())):
        if _S.get(key):
            try:
                closer(_S[key])
            except Exception:
                pass
    harness.shutdown_stack(_S)


class _BrowserTest(unittest.TestCase):
    """Shared page fixture + tiny helpers. Fresh context+page per test."""

    def setUp(self):
        from playwright.sync_api import expect

        self.expect = expect
        self.ctx = harness.new_context(_S['browser'], _S, viewport={'width': 1600, 'height': 900})
        self.page = self.ctx.new_page()
        self.page.set_default_timeout(10_000)
        expect.set_options(timeout=10_000)

    def tearDown(self):
        self.ctx.close()

    def goto(self, qs=''):
        sep = '&' if qs else ''
        self.page.goto(f'http://127.0.0.1:{_S["port"]}/devtools?project_id={_S["pid"]}{sep}{qs}')

    # Locator shorthands for the surfaces under test.
    def composer(self):
        # The Chat page's own composer — the same one a room renders. It replaced the
        # Streams landing's omnibox when General chat became the landing (R407).
        return self.page.get_by_label('Chat message')

    def sidebar(self):
        # 'Chats in this stream' until ae14bdb9 renamed the component's aria-label to
        # 'Chats in this project' (chats are project-scoped, so the component is right).
        # Nothing updated this locator, so EVERY test in this file failed at its first
        # sidebar() call — which means R22's own handover assertion has been blind ever
        # since. Found while extending that handover for the plan pane, 2026-08-16.
        return self.page.get_by_label('Chats in this project')

    def transcript(self):
        # The MESSAGE list, not the sidebar. The sidebar renders each chat's last
        # reply as preview text, so a page-wide text locator matches twice and
        # Playwright's strict mode fails the assertion rather than picking one.
        return self.page.get_by_role('log', name='Conversation transcript')

    def sidebar_row(self, title: str):
        # ONE conversation row. Every unpinned row carries its own 'Pin conversation'
        # button, so scoping only to the sidebar is not enough — the row is the unit.
        return self.sidebar().get_by_role('button').filter(has_text=title).first

    def chat_pill(self):
        return self.page.get_by_label('Switch chat')

    def wait_pinned(self, conv_id, want: bool):
        deadline = time.time() + 5
        while time.time() < deadline:
            row = (
                next(c for c in _general_convs() if c['id'] == conv_id)
                if any(c['id'] == conv_id for c in _general_convs())
                else None
            )
            if row is None:
                rows = _api(
                    f'/api/devtools/conversations/?project_id={_S["pid"]}&stream_id={_S["sid_a"]}'
                )
                row = next(c for c in rows if c['id'] == conv_id)
            if row['pinned'] is want:
                return
            time.sleep(0.2)
        self.fail(f'conversation {conv_id} never reached pinned={want} on the API')


class TestR20Home(_BrowserTest):
    """R20 — the Streams page of stream cards; one click continues a stream's latest chat."""

    def test_home_cards_deep_links_and_shipped_readonly(self):
        expect = self.expect

        # No params -> the CHAT page: the chat composer and the chat list, and NONE of
        # the stream furniture. This is the landing since R407.
        self.goto()
        expect(self.composer()).to_be_visible(timeout=20_000)
        expect(self.sidebar()).to_be_visible()
        expect(self.page.get_by_role('button', name='New workstream')).to_have_count(0)

        # ?tab=streams -> the STREAMS page: stream cards (badges + latest-chat title)
        # + the "New stream" card, and no composer — General chat is not here any more.
        self.goto('tab=streams')
        expect(self.page.get_by_role('button', name='New workstream')).to_be_visible(timeout=20_000)
        expect(self.composer()).to_have_count(0)

        card_a = self.page.get_by_label('Open workstream Checkout flow')
        card_b = self.page.get_by_label('Open workstream Payments')
        card_c = self.page.get_by_label('Open workstream Login revamp')
        expect(card_a).to_be_visible()
        expect(card_a).to_contain_text('Checkout latest')  # latest-chat title on the card
        expect(card_b).to_contain_text('behind ·2')  # behind badge (behind_count=2)
        expect(card_c).to_contain_text('shipped')  # shipped badge

        # One click on a card -> that stream's LATEST conversation thread, directly.
        card_a.click()
        self.page.wait_for_url(re.compile(f'stream={_S["sid_a"]}'))
        self.assertIn(f'stream={_S["sid_a"]}', self.page.url)
        expect(self.transcript().get_by_text('Latest checkout message')).to_be_visible()
        expect(self.sidebar()).to_be_visible()  # a room, not an intermediate list

        # Deep links still work: explicit conversation …
        self.goto(f'stream={_S["sid_a"]}&conv={_S["conv_a1"]}')
        expect(self.transcript().get_by_text('First checkout thought')).to_be_visible()
        # … and the old General ROOM address, which REDIRECTS to the Chat tab (R407):
        # General is a capability now, so ?stream=general names a room that cannot exist.
        self.goto('stream=general')
        self.page.wait_for_url(re.compile('tab=chat'))
        self.assertNotIn('stream=general', self.page.url)
        expect(self.composer()).to_be_visible()
        expect(self.sidebar()).to_be_visible()
        # A redirect that dropped the conversation would be worse than no redirect.
        self.goto(f'stream=general&conv={_S["conv_g2"]}')
        self.page.wait_for_url(re.compile('tab=chat'))
        expect(self.transcript().get_by_text('An older idea to explore')).to_be_visible()

        # Unknown/legacy ?tab= lands on the landing, which is now Chat.
        self.goto('tab=bogus-legacy-tab')
        expect(self.composer()).to_be_visible()

        # The shipped stream's room is read-only.
        self.goto(f'stream={_S["sid_c"]}')
        expect(self.page.get_by_text('Shipped to main')).to_be_visible()
        expect(
            self.page.get_by_text('This workstream shipped — messages here are read-only.').first
        ).to_be_visible()


class TestR21Omnibox(_BrowserTest):
    """R21 — a fresh chat + a submit starts a NEW General chat with the message sent."""

    def _submit_from_home(self, text):
        # "＋ New chat" first: the Chat page seeds the LATEST General conversation on
        # arrival (FB-25), so typing straight into it would APPEND rather than start one.
        # The omnibox used to fold these two steps into one; the guarantee is the same.
        self.goto('tab=chat')
        self.expect(self.sidebar()).to_be_visible(timeout=20_000)
        # "SIDEBAR VISIBLE" != "CONVERSATIONS LOADED" — the panel renders before the fetch
        # fills it (TestR23Pinning._wait_sidebar_contains says the same, for the same
        # reason). Press "New chat" before the list has arrived and, on a slow box, the
        # entry seed resolves AFTER the click and re-selects the latest conversation — so
        # the typed message APPENDS and the second submit's "2 new conversations" reads 1.
        # Natively 5/5 green; on the CI box 2/2 red, 2026-09-25. Wait for a row this
        # fixture always seeds, so the click lands on a page that has finished arriving.
        self.expect(self.sidebar_row('Pinned plan')).to_be_visible(timeout=20_000)
        self.page.get_by_role('button', name='New chat').click()
        box = self.composer()
        self.expect(box).to_be_visible()
        box.fill(text)
        box.press('Enter')

    def test_omnibox_new_chat_failure_visible_and_pinned_chips(self):
        expect = self.expect
        before = _general_convs()
        ids0 = {c['id'] for c in before}

        # First submit: lands in General with the typed message already in the thread.
        # STUB-AUTHFAIL: the stub CLI ends this turn as the vendor refusing the credential.
        msg1 = 'Omnibox browser-gate message one STUB-AUTHFAIL'
        self._submit_from_home(msg1)
        # .first: the text renders in the thread AND as the new chat's row in the
        # left panel (title falls back to the message preview) — both are correct.
        expect(self.page.get_by_text(msg1).first).to_be_visible()
        # No LLM in this stack: the turn resolves to the CLI's honest auth-failure
        # text. The thread must show the typed message AND that failure — never a
        # silent empty chat (BUG-1 guard). (A red SSE {error} bubble additionally
        # renders on transport-level failures; not deterministically triggerable here.)
        expect(
            # The wording is the runtime's, not ours, and it CHANGES: #770 (the always-open
            # setup door) replaced the login error with "no Claude connection" and left this
            # alternation matching nothing — the gate went red on main and no one saw it,
            # because a preflight-owned journey runs on a PR's `ready` label and never on main.
            # Match on the GUARANTEE (an honest failure is shown at all), listing every
            # wording this stack can answer with rather than the one it answered with once.
            # Since ef679de7 an errored CLI turn raises our OWN authored sentence (the
            # sign-in to renew, or the generic model error) instead of the CLI's text.
            self.page.get_by_text(
                re.compile(
                    'Not logged in|AI service error|Request failed|no Claude connection'
                    '|sign-in expired|error instead of an answer'
                    # The desktop backend, a project with no stored subscription token.
                    '|Claude is not connected for this project'
                )
            ).first
        ).to_be_visible(timeout=15_000)

        # The API agrees: exactly one NEW General conversation, holding the message.
        after1 = _general_convs()
        new1 = [c for c in after1 if c['id'] not in ids0]
        self.assertEqual(len(new1), 1, f'expected 1 new conversation, got {new1}')
        msgs = _api(f'/api/devtools/conversations/{new1[0]["id"]}/messages/?project_id={_S["pid"]}')
        self.assertTrue(
            any(m['role'] == 'user' and m['content'] == msg1 for m in msgs['messages']),
            f'typed message not persisted: {msgs}',
        )

        # Second submit: ANOTHER new conversation (the omnibox never appends).
        msg2 = 'Omnibox browser-gate message two'
        self._submit_from_home(msg2)
        expect(self.page.get_by_text(msg2).first).to_be_visible()
        after2 = _general_convs()
        new2 = [c for c in after2 if c['id'] not in ids0]
        self.assertEqual(len(new2), 2, f'expected 2 new conversations, got {new2}')
        self.assertNotEqual(new2[0]['id'], new2[1]['id'])

        # The pinned-chip row and its "All chats (N)" counter were the Streams landing's,
        # and went with the omnibox (R407). What survives of the clause — pinned General
        # chats are surfaced, and surfaced FIRST — is the Chat page's sidebar, which R23
        # asserts in full. Here: the chat the submit created is listed on the Chat page.
        self.goto('tab=chat')
        expect(self.sidebar()).to_be_visible(timeout=20_000)
        expect(self.sidebar().get_by_text('Pinned plan', exact=True)).to_be_visible()


class TestR23Pinning(_BrowserTest):
    """R23 — pin/unpin everywhere chats are listed; pinned surface first; persists."""

    def _sidebar_text(self):
        return self.sidebar().inner_text()

    def _wait_sidebar_contains(self, *needles, timeout_ms=20_000):
        # "Sidebar visible" != "conversations loaded" — the panel container renders
        # before the fetch fills the sections, so an immediate inner_text() read races
        # on slow runners (bit us in CI). Poll for the needles before asserting order.
        deadline = time.time() + timeout_ms / 1000
        txt = ''
        while time.time() < deadline:
            txt = self._sidebar_text()
            if all(n in txt for n in needles):
                return txt
            self.page.wait_for_timeout(150)
        self.fail(f'sidebar never showed {needles!r}; last text: {txt!r}')

    def test_pin_unpin_everywhere_persists(self):
        expect = self.expect

        # Pin "Older idea" from the left panel (hover reveals the toggle). General is the
        # Chat page now; ?stream=general's redirect to it is R20's clause, not this one's.
        self.goto('tab=chat')
        expect(self.sidebar()).to_be_visible(timeout=20_000)
        row = self.sidebar_row('Older idea')
        row.hover()
        row.get_by_role('button', name='Pin conversation', exact=True).click()
        self.wait_pinned(_S['conv_g2'], True)

        # Pinned section renders ABOVE unpinned (panel order: Pinned › row › Chats).
        # (section labels are text-transform: uppercase, so innerText says PINNED/CHATS)
        txt = self._wait_sidebar_contains('PINNED', 'Older idea', 'CHATS')
        self.assertLess(txt.index('PINNED'), txt.index('Older idea'), txt)
        self.assertLess(txt.index('Older idea'), txt.index('CHATS'), txt)

        # Survives a reload (server-side persistence, already proven via the API).
        self.page.reload()
        expect(self.sidebar()).to_be_visible(timeout=20_000)
        txt = self._wait_sidebar_contains('PINNED', 'Older idea', 'CHATS')
        self.assertLess(txt.index('PINNED'), txt.index('Older idea'), txt)
        self.assertLess(txt.index('Older idea'), txt.index('CHATS'), txt)

        # COVERAGE LOST 2026-09-20, deliberately and with its reason recorded: R23's
        # "unpin via the OTHER listing surface (the room-bar pill menu) is reflected in
        # the panel without a refresh" clause was exercised by opening the PREVIEW, whose
        # toggle no longer exists. The pill still appears — it is the rail handover, which
        # the PLAN pane also triggers — so the clause is restorable by driving a plan open
        # here instead. That needs a plan fixture in this stack and a live browser run to
        # prove, so it is a follow-up rather than a guess left in a gate
        # (docs/PREVIEW_REMOVAL_PLAN.md §6). Unpin via the panel, which still holds.
        self.sidebar().get_by_text('Older idea', exact=True).click()
        row = self.sidebar_row('Older idea')
        row.hover()
        row.get_by_role('button', name='Unpin conversation', exact=True).click()
        self.wait_pinned(_S['conv_g2'], False)
        expect(self.sidebar()).to_be_visible()
        txt = self._wait_sidebar_contains('CHATS', 'Older idea')
        self.assertLess(txt.index('CHATS'), txt.index('Older idea'), txt)

        # Stream rooms offer the same toggle on their rows.
        self.goto(f'stream={_S["sid_a"]}')
        expect(self.sidebar()).to_be_visible()
        row = self.sidebar_row('Checkout kickoff')
        row.hover()
        row.get_by_role('button', name='Pin conversation', exact=True).click()
        self.wait_pinned(_S['conv_a1'], True)

        # A pinned GENERAL chat surfaces on the CHAT page, pinned-first. (It used to chip
        # on the Streams landing; that row left with the omnibox — R407 / R21 above.)
        self.goto('tab=chat')
        expect(self.sidebar()).to_be_visible(timeout=20_000)
        txt = self._wait_sidebar_contains('PINNED', 'Pinned plan')
        self.assertLess(txt.index('PINNED'), txt.index('Pinned plan'), txt)


if __name__ == '__main__':
    unittest.main()
