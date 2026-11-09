"""Shared real-stack fixture for the Plan-mode browser gates (R140).

Split out of `test_browser_plan_mode.py` (1,988 lines) on 2026-08-21. What these gates
drive is expensive — a server serving the BUILT SPA over a seeded fixture repo, plus a
Chromium — so the stack boots ONCE PER PROCESS and every plan module aliases this
`setUpModule`. Teardown hangs off `atexit`, not `tearDownModule`, because a per-module
teardown would close the stack the next module still needs.

This is the shape `_canvas_fixture.py` already uses for the workflow-canvas gates. A
naive split would have paid that boot four times over and bought nothing.
"""

import atexit
import json
import os
import re
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))  # siblings, by bare name

import _browser_harness as harness  # noqa: E402

_S = {}


def setUpModule():
    """Idempotent: the first plan module to run boots the stack, the rest no-op."""
    if _S:
        return
    # This is a GATE: missing deps must go RED with a hint, never silently skip.
    harness.require_browser_deps()
    from playwright.sync_api import sync_playwright

    _S.update(harness.boot_stack())
    _seed_plans()
    _S['pw'] = sync_playwright().start()
    _S['browser'] = _S['pw'].chromium.launch(headless=True)
    atexit.register(_shutdown)


def _shutdown():
    for key, closer in (('browser', lambda b: b.close()), ('pw', lambda p: p.stop())):
        if _S.get(key):
            try:
                closer(_S[key])
            except Exception:
                pass
    harness.shutdown_stack(_S)


# ── the seeded plan turn ─────────────────────────────────────────────────────
# Shaped exactly like a real plan turn's assistant message: prose, then the metadata
# fence the platform parses (plans.parse_plan_fence) and the client re-derives the card
# from (helpers.decodePlanFence). Both decoders see these same bytes.
PLAN_TITLE = 'Refactor the checkout flow'

PLAN_PROSE = (
    'I read the checkout code and wrote a plan.\n\n'
    '## Current state\n\n'
    '`README.md` is the only file in this repo today.\n\n'
    '## Goal\n\n'
    'Split checkout into steps.\n\n'
    '## Out of scope\n\n'
    'Payments.\n'
)

PLAN_FENCE = (
    '```varic-plan\n' + json.dumps({'title': PLAN_TITLE, 'cited_files': ['README.md']}) + '\n```\n'
)

PLAN_MESSAGE = PLAN_PROSE + '\n' + PLAN_FENCE

EDIT_TITLE = 'Tighten the login flow'

EDIT_MESSAGE = (
    'Here is the login plan.\n\n## Goal\n\nOne login screen.\n\n'
    '```varic-plan\n' + json.dumps({'title': EDIT_TITLE, 'cited_files': []}) + '\n```\n'
)

# Two plans that exist only so a test may WRECK them: one has its repo file deleted (the
# real degraded read), one is saved against a stubbed 409. Neither may be a fixture another
# assertion depends on.
DEGRADED_TITLE = 'Plan whose file went missing'

DEGRADED_MESSAGE = (
    'Here is the plan for the missing file case.\n\n## Goal\n\nSurvive a deleted file.\n\n'
    '```varic-plan\n' + json.dumps({'title': DEGRADED_TITLE, 'cited_files': []}) + '\n```\n'
)

CONFLICT_TITLE = 'Plan two people are editing'

CONFLICT_MESSAGE = (
    'Here is the shared plan.\n\n## Goal\n\nOne document, two editors.\n\n'
    '```varic-plan\n' + json.dumps({'title': CONFLICT_TITLE, 'cited_files': []}) + '\n```\n'
)

# plans.py's machine tokens, verbatim. NONE of them may ever reach the screen — the pane
# maps each to a sentence, and this list is what proves the map is actually consulted.
DEGRADED_TOKENS = ('not_materialized', 'no_repo_path', 'file_missing', 'unreadable', 'write_failed')

# The 409 sentences each plane really sends (web.py's two HTTPException bodies and
# api.py's `Plan changed by {who}` branch) — copied here so a server that stops sending
# one is a RED test rather than a pane that quietly falls back to its own wording.
CONFLICT_CASES = {
    # cloud: a named teammate. R144's must-pass — "your Save is refused, and the refusal
    # NAMES them" — is this row and nothing else.
    'teammate': {
        'error': 'Plan changed by kate@example.com — reload it before saving again.',
        'reason': 'stale_revision',
        'updated_by': 'kate@example.com',
        'heading': 'kate@example.com saved this plan while you were editing',
    },
    # local: your own second window. Nobody else is involved, and saying "outside the app"
    # about the app's own other window is simply false.
    'other_window': {
        'error': 'This plan was saved somewhere else — reload it before saving again.',
        'reason': 'stale_revision',
        'updated_by': '',
        'heading': 'This plan was saved in another window',
    },
    # local: the user's own editor, genuinely outside the app.
    'external_edit': {
        'error': 'This plan changed outside the app — reload it before saving.',
        'reason': 'external_edit',
        'updated_by': '',
        'heading': 'This plan was edited outside the app',
    },
}

THEIR_BYTES = '## Goal\n\nThe version that won the race.\n'

LONG_TITLE = 'Long plan that must scroll inside its own pane'

# Long ENOUGH to overflow the pane vertically, plus one very long unbroken line — the
# two ways a document makes a container grow a scrollbar it should not have.
LONG_BODY = '\n\n'.join(
    [
        f'## Section {i}\n\nSome plan prose for section {i} that runs a little wide.'
        for i in range(1, 41)
    ]
    + ['`' + ('x' * 400) + '`']
)

LONG_MESSAGE = (
    LONG_BODY
    + '\n\n```varic-plan\n'
    + json.dumps({'title': LONG_TITLE, 'cited_files': []})
    + '\n```\n'
)

# A review turn's assistant message (slice 3). A review writes NOTHING — the message is the
# artifact — so unlike a plan these need no store row at all, which is also why the reloaded
# path is the only path: there is no done frame after a refresh, just these bytes.
REVIEW_PROSE = (
    'I read the diff for this stream.\n\n'
    '- `hello.py` drops the return value of `save()`.\n'
    '- No test covers the empty-name case.\n'
)

REVIEW_FINDINGS_MESSAGE = (
    REVIEW_PROSE
    + '\n```varic-review\n'
    + json.dumps({'findings': 2, 'files_reviewed': ['hello.py', 'README.md']})
    + '\n```\n'
)

# findings: 0 is a RESULT, not an absence — the one number a falsy test would swallow.
REVIEW_CLEAN_MESSAGE = (
    'I read the diff and found nothing to fix.\n\n```varic-review\n'
    + json.dumps({'findings': 0, 'files_reviewed': ['hello.py']})
    + '\n```\n'
)

# A malformed fence degrades to PROSE: no card, no CTA, and the text still renders.
REVIEW_BROKEN_MESSAGE = 'I looked at the changes.\n\n```varic-review\n{"findings": "two"}\n```\n'

# modes.ts — the two composer placeholders, verbatim (typographic characters and all).
# (They lived in helpers.ts until the mode roster moved next door.)
DEFAULT_PLACEHOLDER = 'Ask the agents to plan, build, review, or explain…'

PLAN_PLACEHOLDER = 'Describe what you want built — Plan explores your code first and writes a plan.'

REVIEW_PLACEHOLDER = (
    'Ask about this workstream’s changes — Review reads the real diff before it answers.'
)

REVIEW_REASON = 'Review reads a workstream’s changes — open a workstream chat.'

BUILD_DIRTY_REASON = 'Save your edits first — extraction reads the saved plan.'

# JS: the nearest ancestor with a real (non-transparent) background — what a human
# actually sees behind a piece of text whose own background is transparent.
JS_EFFECTIVE_BG = """
el => {
  let n = el
  while (n) {
    const bg = getComputedStyle(n).backgroundColor
    if (bg && bg !== 'transparent' && !/^rgba\\(\\s*0,\\s*0,\\s*0,\\s*0\\s*\\)$/.test(bg)) return bg
    n = n.parentElement
  }
  return getComputedStyle(document.documentElement).backgroundColor
}
"""

JS_SCROLL_PARENT = """
el => {
  let n = el.parentElement
  while (n) {
    const oy = getComputedStyle(n).overflowY
    if ((oy === 'auto' || oy === 'scroll') && n.scrollHeight > n.clientHeight) {
      return { tag: n.tagName, scrollW: n.scrollWidth, clientW: n.clientWidth,
               scrollH: n.scrollHeight, clientH: n.clientHeight }
    }
    n = n.parentElement
  }
  return null
}
"""

# The TRANSCRIPT's text, found by walking up from a message to its scroll container rather
# than by a brittle selector. Scoped on purpose: the chat LIST renders raw message bytes
# (see the fence-leak finding), and asserting over the whole body would fold that separate
# defect into every assertion made here.
JS_TRANSCRIPT_TEXT = """
el => {
  let n = el.parentElement
  while (n) {
    const oy = getComputedStyle(n).overflowY
    if (oy === 'auto' || oy === 'scroll') return n.innerText
    n = n.parentElement
  }
  return document.body.innerText
}
"""


def _rgb(value: str) -> tuple[float, float, float]:
    nums = [float(n) for n in re.findall(r'[\d.]+', value)]
    if len(nums) < 3:
        raise AssertionError(f'not a color: {value!r}')
    return nums[0], nums[1], nums[2]


def _luminance(color: str) -> float:
    def chan(c):
        c = c / 255
        return c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4

    r, g, b = (chan(c) for c in _rgb(color))
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


def _contrast(fg: str, bg: str) -> float:
    a, b = _luminance(fg), _luminance(bg)
    hi, lo = max(a, b), min(a, b)
    return (hi + 0.05) / (lo + 0.05)


def _json_route(body: dict):
    """A route handler that answers 200 with `body`.

    A FACTORY, not `lambda route, b=body:`. Playwright counts the handler's parameters and
    passes the Request into a second one when it exists, so the default-argument spelling
    quietly receives a Request in `b` — the handler then dies inside json.dumps and the
    failure surfaces on the next assertion, nowhere near its cause."""
    payload = json.dumps(body)

    def handler(route):
        route.fulfill(status=200, content_type='application/json', body=payload)

    return handler


def _seed_plans():
    """Seed plan turns through the backend's OWN code -- its models and `devtools.plans`,
    against the database the running server has open -- so the rows and the revision
    counter come from the real code path (`plans.create_plan`), not from hand-written SQL.

    A plan is a ROW here: nothing is written into the folder (`path` is always null)."""
    plans = {
        'card': (PLAN_TITLE, PLAN_MESSAGE),
        'edit': (EDIT_TITLE, EDIT_MESSAGE),
        'long': (LONG_TITLE, LONG_MESSAGE),
        'degraded': (DEGRADED_TITLE, DEGRADED_MESSAGE),
        'conflict': (CONFLICT_TITLE, CONFLICT_MESSAGE),
    }
    # Review turns, on the WORKSTREAM -- the only place a review can exist. Nothing is
    # created in any store: the message IS the artifact, so these are just seeded turns.
    # `review_built` is its own conversation: the drafting test really creates a ticket and
    # appends a success message, and a fixture another test reads must not be edited
    # underneath it.
    reviews = {
        'review_findings': ('Review with findings', REVIEW_FINDINGS_MESSAGE),
        'review_built': ('Review whose fixes get drafted', REVIEW_FINDINGS_MESSAGE),
        'review_clean': ('Review with nothing to fix', REVIEW_CLEAN_MESSAGE),
        'review_broken': ('Review whose fence broke', REVIEW_BROKEN_MESSAGE),
    }
    _S.update(
        harness.orm(
            _S,
            harness.SEED_HELPERS
            + f"""
import plans_core
from devtools import plans as plans_mod
PLANS = json.loads({json.dumps(json.dumps(plans))!s})
REVIEWS = json.loads({json.dumps(json.dumps(reviews))!s})
out = {{}}
for key, (title, message) in PLANS.items():
    cid, (_, msg_id) = mk_conv(title, None, [('user', 'Plan this: ' + title), ('assistant', message)])
    plans_mod.create_plan(
        project, DevToolsConversation.objects.get(pk=cid),
        message_id=msg_id, title=title, content=plans_core.plan_body(message),
    )
    out['conv_' + key], out['msg_' + key] = cid, msg_id
# An EMPTY conversation for the live path: the stubbed done frame names this conversation,
# so the transcript holds exactly the turn under test and nothing else. ON THE WORKSTREAM
# (R418): a General chat offers NO mode at all, so the conversation that proves "arming
# works" has to be one where arming is a thing.
out['conv_live'] = mk_conv('Live plan turn', {_S['sid_a']}, [])[0]
# An EMPTY GENERAL conversation, for the gates that assert what General does NOT offer.
out['conv_general'] = mk_conv('General chat with no modes', None, [])[0]
for key, (title, message) in REVIEWS.items():
    out['conv_' + key] = mk_conv(
        title, {_S['sid_a']}, [('user', 'Review the changes'), ('assistant', message)])[0]
""",
        )
    )


class _PlanTest(unittest.TestCase):
    # Every page here is the DESKTOP page: the harness gives each context the preload
    # bridge (`window.varic`, backend 'django'), because that is the only window this
    # server is ever shown in. The SPA decides "this computer" from a local project AND the
    # bridge, which is what Review's chip keys off. `DESKTOP = True` on a subclass is kept
    # as a statement of what that class depends on; it no longer switches anything.
    DESKTOP = True

    def setUp(self):
        from playwright.sync_api import expect

        self.expect = expect
        self.ctx = harness.new_context(_S['browser'], _S, viewport={'width': 1600, 'height': 900})
        self.page = self.ctx.new_page()
        self.page.set_default_timeout(10_000)
        expect.set_options(timeout=10_000)

    def tearDown(self):
        self.ctx.close()

    def goto_conv(self, conv_id):
        self.page.goto(
            f'http://127.0.0.1:{_S["port"]}/devtools'
            # General is the Chat CAPABILITY since R407; ?stream=general only redirects here.
            f'?project_id={_S["pid"]}&tab=chat&conv={conv_id}'
        )

    def goto_stream_conv(self, stream_id, conv_id):
        self.page.goto(
            f'http://127.0.0.1:{_S["port"]}/devtools'
            f'?project_id={_S["pid"]}&stream={stream_id}&sview=chat&conv={conv_id}'
        )

    # ── locators ─────────────────────────────────────────────────────────────
    def card(self, title):
        # The whole card is ONE button (PlanCard: "a card with a separate Open affordance
        # invites the click that does nothing"), and this is its accessible name.
        return self.page.get_by_role(
            'button', name=f'Created plan: {title} — open the plan pane', exact=True
        )

    def composer(self):
        return self.page.get_by_label('Chat message')

    def plan_chip(self):
        return self.page.get_by_role('button', name='Plan', exact=True)

    def review_chip(self):
        return self.page.get_by_role('button', name='Review', exact=True)

    def empty_state_mode(self, label):
        """The blank screen's mode button (2026-08-16 — the four prefill starters are gone).

        It ARMS off the same chatModes() roster the composer chip does, so the two are the
        same control twice on one screen. They are named apart on purpose — '<label> mode'
        here, the bare label on the chip — because a single locator that resolves to both
        cannot say which one a test is talking about."""
        return self.page.get_by_role('button', name=f'{label} mode', exact=True)

    def open_reason(self):
        """The tooltip that is OPEN right now.

        Matching on the sentence alone is ambiguous since the empty state carries Review's
        reason too: a Chakra tooltip stays MOUNTED (data-state="closed") once it has been
        opened, so a closed one and an open one both match the text and the assertion dies
        of strict mode instead of telling you anything about the product."""
        return self.page.locator('[data-scope="tooltip"][data-part="content"][data-state="open"]')

    def remove_plan(self):
        return self.page.get_by_role('button', name='Remove Plan mode', exact=True)

    def turn_off_mode(self, label):
        """The BLANK SCREEN's ✕ — named apart from the chip's ('Remove <label> mode') for
        the same reason the two toggles are: on an empty chat both are on screen at once,
        and a name that resolves to two controls tells neither a screen reader nor a test
        which one it is talking about."""
        return self.page.get_by_role('button', name=f'Turn off {label} mode', exact=True)

    def editor(self):
        return self.page.get_by_label('Plan markdown source')

    def build(self):
        # The CTA reads "Extract tickets" — the button only creates tickets, it never
        # runs them. The WIRE is still Build: plan_id, built_at,
        # _claim_plan_for_build. The helper keeps the wire's name; the locator uses the
        # label a human actually reads.
        return self.page.get_by_role('button', name='Extract tickets', exact=True)

    def save(self):
        return self.page.get_by_role('button', name='Save', exact=True)

    def open_pane(self, title, conv_key):
        self.goto_conv(_S[f'conv_{conv_key}'])
        self.expect(self.card(title)).to_be_visible(timeout=20_000)
        self.card(title).click()
        self.expect(self.editor()).to_be_visible()

    def set_color_mode(self, mode):
        """Click the APP's own toggle (Nav, inside PageShellSimple) and prove it landed.

        Playwright's color_scheme= only sets the media query; this app resolves its mode
        through next-themes and stamps a class on <html>, so the class is the only honest
        evidence the mode changed — and the reason a dark screenshot can otherwise come
        back byte-identical to the light one."""
        want_label = 'Switch to dark mode' if mode == 'dark' else 'Switch to light mode'
        toggle = self.page.get_by_role('button', name=want_label, exact=True)
        if toggle.count():
            toggle.click()
        self.page.wait_for_function(
            'want => document.documentElement.classList.contains(want)', arg=mode
        )
        self.assertIn(
            mode,
            self.page.locator('html').get_attribute('class') or '',
            'the color-mode toggle did not reach <html>',
        )
