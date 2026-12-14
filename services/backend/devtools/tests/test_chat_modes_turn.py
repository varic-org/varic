"""Chat modes v1, CLOUD plane — the TURN itself (docs/private/CHAT_MODES_V1_PLAN.md §2/§6a).

What a mode does to one request, before any document exists:

  1. **The gate (§2).** A mode this build does not know is refused AT THE DOOR, with the
     roster named, and before a single row is written.
  2. **The caching MUST-DO (§6a), as bytes.** The council's first precondition: cache at the
     FRONT, append the mode's instructions to the TAIL. Wrong placement is invisible on the
     local plane's subscription and billed on every metered turn here, so it is pinned as
     bytes rather than described.
  3. **The advertisement.** `/me/` says what this deployment actually supports, because a
     ninja Schema DROPS an unknown field rather than refusing it — newer desktop against
     older cloud is the ordinary state of the world after every release.

Run:
    infra/scripts/backend_tests.sh devtools.tests.test_chat_modes_turn
"""

import json
import unittest
from types import SimpleNamespace
from unittest.mock import patch

from django.contrib.auth.models import User
from django.test import Client, TestCase

from ..api import CHAT_MODES, PLAN_MODE_INSTRUCTIONS, _append_mode_tail, _assert_chat_mode
from ..factories import mkproject
from ..models import DevToolsConversation, DevToolsMessage
from .test_chat_usage_rounds import _MODEL, _Round, _usage
from .test_chat_vendor_rounds import _Base


# ───────────────────────────── the mode gate (§2) ────────────────────────────
class ModeGateTest(TestCase):
    """A mode this build does not know is refused AT THE DOOR.

    The alternative — accept it and run an ordinary turn — is the failure the plan names
    explicitly: the chip claims Plan, the turn is not one, and the client waits forever for
    a plan card no done frame will ever carry."""

    def test_empty_mode_is_todays_turn(self):
        self.assertEqual(_assert_chat_mode(''), '')
        self.assertEqual(_assert_chat_mode(None), '')

    def test_plan_is_accepted_and_whitespace_trimmed(self):
        self.assertEqual(_assert_chat_mode('  plan '), 'plan')

    def test_unknown_mode_raises_with_the_roster_named(self):
        from ninja.errors import HttpError

        with self.assertRaises(HttpError) as ctx:
            _assert_chat_mode('debug')
        self.assertEqual(ctx.exception.status_code, 400)
        # Naming what IS supported is the difference between a refusal a client can act on
        # and one it can only report.
        self.assertIn('plan', str(ctx.exception))

    def test_unknown_mode_is_a_pre_stream_400_not_a_mid_stream_frame(self):
        user = User.objects.create_user('u1', 'u1@t.com', 'pw')
        project = mkproject(name='P', owner=user, github_repo='o/r')
        client = Client()
        client.force_login(user)
        resp = client.post(
            f'/api/devtools/chat/stream/?project_id={project.id}',
            data=json.dumps({'message': 'hi', 'mode': 'debug'}),
            content_type='application/json',
        )
        self.assertEqual(resp.status_code, 400)
        # Nothing was written: a refused turn must not leave a half-conversation behind.
        self.assertEqual(DevToolsConversation.objects.count(), 0)
        self.assertEqual(DevToolsMessage.objects.count(), 0)


# ─────────────────── §6a: the caching MUST-DO, as bytes ──────────────────────
class CachePrefixTest(TestCase):
    """THE COUNCIL'S FIRST PRECONDITION, pinned.

    'Cache the conversation at the FRONT; append the active mode's instructions to the
    TAIL.' Everything a provider caches — the system block and every message before the
    newest one — must be BYTE-IDENTICAL whether or not the chip is armed. Wrong placement
    costs nothing visible on the local plane's subscription and is paid on every metered
    turn here, which is exactly why it is asserted rather than described."""

    def _messages(self):
        return [
            {'role': 'user', 'content': 'first question'},
            {'role': 'assistant', 'content': 'first answer'},
            {'role': 'user', 'content': 'second question'},
        ]

    def test_front_prefix_is_byte_identical_across_mode_toggles(self):
        plain, planned = self._messages(), self._messages()
        _append_mode_tail(plain, '')
        _append_mode_tail(planned, 'plan')
        # Every message except the newest is untouched — byte for byte.
        self.assertEqual(plain[:-1], planned[:-1])

    def test_the_tail_is_appended_to_the_last_user_message_only(self):
        msgs = self._messages()
        _append_mode_tail(msgs, 'plan')
        self.assertEqual(msgs[-1]['content'], f'second question\n\n{PLAN_MODE_INSTRUCTIONS}')

    def test_an_unarmed_turn_is_byte_identical_to_before_modes_existed(self):
        msgs = self._messages()
        before = [dict(m) for m in msgs]
        _append_mode_tail(msgs, '')
        self.assertEqual(msgs, before)

    def test_the_instructions_are_never_in_the_prefix(self):
        msgs = self._messages()
        _append_mode_tail(msgs, 'plan')
        for m in msgs[:-1]:
            self.assertNotIn('PLAN MODE', m['content'])

    def test_an_attachment_turn_appends_a_trailing_text_block(self):
        """The block-list content shape (_fold_attachment_blocks) still gets a TAIL — after
        the images, which is still the tail — and every preceding block is untouched."""
        msgs = [
            {
                'role': 'user',
                'content': [
                    {'type': 'text', 'text': 'look at this'},
                    {'type': 'image', 'source': {'type': 'base64', 'data': 'x'}},
                ],
            }
        ]
        before = [dict(b) for b in msgs[0]['content']]
        _append_mode_tail(msgs, 'plan')
        self.assertEqual(msgs[0]['content'][:2], before)
        self.assertEqual(msgs[0]['content'][2], {'type': 'text', 'text': PLAN_MODE_INSTRUCTIONS})

    def test_nothing_is_appended_when_the_last_turn_is_not_the_user(self):
        """A transcript whose tail is an assistant turn is not a turn being sent; stapling
        instructions onto the model's own words would put them in its mouth."""
        msgs = [{'role': 'user', 'content': 'q'}, {'role': 'assistant', 'content': 'a'}]
        before = [dict(m) for m in msgs]
        _append_mode_tail(msgs, 'plan')
        self.assertEqual(msgs, before)


# ───────────── R287: a plan turn with no card names the miss ─────────────
class PlanShapeMissFrameTest(_Base):
    def turn(self, answer, mode='plan'):
        self.project.provider_pin = ''
        self.project.save(update_fields=['provider_pin'])
        text = SimpleNamespace(type='text', text=answer)
        reply = _Round([text], answer, 'end_turn', _usage(10, 3, 0, 0))
        messages = SimpleNamespace(stream=lambda **_kw: reply, create=lambda **_kw: reply)
        with (
            patch('devtools.api._resolve_anthropic_key', return_value='test-key'),
            patch(
                'llm_core.vendor_http.anthropic_client',
                return_value=SimpleNamespace(messages=messages),
            ),
        ):
            res = self._post({'message': 'plan it', 'model': _MODEL, 'mode': mode})
        self.assertEqual(res.status_code, 200)
        return self._frames(res)[-1]

    def test_a_plan_that_answered_in_prose_says_so_last_and_names_the_model(self):
        done = self.turn('Just do the thing.')
        self.assertEqual(
            done['shape_miss'], {'mode': 'plan', 'reason': 'absent', 'model': done['model_used']}
        )
        self.assertEqual(list(done)[-2:], ['shape_miss', 'context'])

    def test_an_unarmed_turn_never_carries_the_key(self):
        self.assertNotIn('shape_miss', self.turn('Just do the thing.', mode=''))

    def test_the_notice_survives_a_reload(self):
        from ..api.conversations import messages_of

        done = self.turn('Just do the thing.')
        msg = DevToolsMessage.objects.get(id=done['message_id'])
        self.assertEqual(msg.shape_miss, done['shape_miss'])
        reloaded = {m.id: m for m in messages_of(msg.conversation).messages}
        self.assertEqual(reloaded[done['message_id']].shape_miss, done['shape_miss'])

    def test_an_unarmed_turn_stores_no_notice(self):
        done = self.turn('Just do the thing.', mode='')
        self.assertIsNone(DevToolsMessage.objects.get(id=done['message_id']).shape_miss)


# ──────────────── the peer advertises what it can actually do ────────────────
class ChatModeAdvertisementTest(TestCase):
    """§2 — a desktop cannot tell a dropped field from an honored one.

    `ChatRequest` is a plain ninja Schema with no `extra='forbid'`, so a deployment that
    predates a mode DROPS `{"mode": "plan"}` rather than refusing it: the POST succeeds, an
    ordinary turn runs and is billed, and the desktop's chip claims a capability that was
    never exercised. A desktop is OTA'd independently of the cloud it talks to, so newer
    client / older server is the ordinary state of the world after every release.

    The close is here, on a surface the desktop already calls: this deployment SAYS what it
    supports, and the desktop refuses what is not on the list (orchestrator
    `web._clean_cloud_mode` / `cloud.peer_chat_modes`). An older deployment omits the key
    entirely, which is the honest answer "I have never heard of chat modes"."""

    def setUp(self):
        self.user = User.objects.create_user('maintainer', 'f@t.com', 'pw')
        self.client.force_login(self.user)

    def test_me_advertises_this_deployments_chat_modes(self):
        body = self.client.get('/api/devtools/me/').json()
        self.assertEqual(body['chat_modes'], sorted(CHAT_MODES))

    def test_the_advertisement_is_the_constant_the_chat_loop_itself_checks(self):
        # Two lists would drift, and the whole value of the advertisement is that it is
        # true. Review is on it for every project: it reads the Changes pane's own diff.
        self.assertEqual(
            self.client.get('/api/devtools/me/').json()['chat_modes'], ['plan', 'review']
        )


if __name__ == '__main__':
    unittest.main()
