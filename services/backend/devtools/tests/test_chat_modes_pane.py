"""Chat modes v1, CLOUD plane — the plan DOCUMENT and its routes (§6, §5–§8).

The row is the document: no file is ever materialized, because the server clone reaches no
human. On top of that store sit the three routes the pane drives, and the 409 that is the
product — a stale `base_revision` refuses, NAMES who saved, and hands back the bytes to
reload from. There is no force flag, and the test that would prove one works is deliberately
absent: overwrite-anyway is authority nobody granted.

Restore is here too (R140), and it writes NOTHING — the one edit a user must be able to back
out of by walking away, which on this plane would also be a write against a document a
teammate may be editing.

Run:
    infra/scripts/backend_tests.sh devtools.tests.test_chat_modes_pane
"""

import json
import unittest

from django.contrib.auth.models import User
from django.test import Client, TestCase

import plans_core

from .. import plans as plans_mod
from ..factories import mkproject
from ..harness.chat_modes import PLAN_TEXT, _conv, _msg, _plan
from ..models import DevToolsMessage, DevToolsPlan


# ─────────────────────── §6: the row is the document ─────────────────────────
class PlanStoreTest(TestCase):
    def setUp(self):
        self.user = User.objects.create_user('maintainer', 'f@t.com', 'pw')
        self.other = User.objects.create_user('mate', 'mate@t.com', 'pw')
        self.project = mkproject(name='P', owner=self.user, github_repo='o/r')
        self.conversation = _conv(self.project, self.user)

    def test_a_new_plan_starts_at_revision_1_and_materializes_nothing(self):
        plan = _plan(self.project, self.conversation)
        self.assertEqual(plan.revision, 1)
        # THE cloud rule (§6): no file, ever. `path` exists only so the two planes answer
        # one shape.
        self.assertIsNone(plan.path)
        self.assertIsNone(plan.updated_by)

    def test_create_is_idempotent_on_message_id(self):
        """A re-delivered done frame must not reset a document someone has since edited."""
        plan = _plan(self.project, self.conversation, content='first')
        plans_mod.write_plan(
            self.project, plan.message_id, 'edited', base_revision=1, user=self.user
        )
        again = plans_mod.create_plan(
            self.project, self.conversation, message_id=plan.message_id, title='T', content='first'
        )
        self.assertEqual(again.content, 'edited')
        self.assertEqual(DevToolsPlan.objects.count(), 1)

    def test_write_increments_revision_exactly_once_and_records_the_author(self):
        plan = _plan(self.project, self.conversation)
        saved = plans_mod.write_plan(
            self.project, plan.message_id, 'v2', base_revision=1, user=self.user
        )
        self.assertEqual(saved.revision, 2)
        self.assertEqual(saved.content, 'v2')
        self.assertEqual(saved.updated_by, self.user)
        saved = plans_mod.write_plan(
            self.project, plan.message_id, 'v3', base_revision=2, user=self.other
        )
        self.assertEqual(saved.revision, 3)
        self.assertEqual(saved.updated_by, self.other)

    def test_a_stale_base_revision_raises_with_the_current_plan_attached(self):
        plan = _plan(self.project, self.conversation)
        plans_mod.write_plan(
            self.project, plan.message_id, 'theirs', base_revision=1, user=self.other
        )
        with self.assertRaises(plans_mod.PlanConflict) as ctx:
            plans_mod.write_plan(
                self.project, plan.message_id, 'mine', base_revision=1, user=self.user
            )
        current = ctx.exception.current
        self.assertEqual(current['content'], 'theirs')
        self.assertEqual(current['revision'], 2)
        self.assertEqual(current['updated_by'], 'mate@t.com')
        # The loser's bytes were NOT written — that is the whole point.
        self.assertEqual(plans_mod.read_plan(self.project, plan.message_id).content, 'theirs')

    def test_a_plan_is_invisible_across_projects(self):
        """Scoped in the QUERY: an unscoped lookup would let one workspace confirm another's
        plan exists by the shape of the error."""
        plan = _plan(self.project, self.conversation)
        stranger = mkproject(name='Q', owner=self.other, github_repo='o/q')
        self.assertIsNone(plans_mod.read_plan(stranger, plan.message_id))


# ───────────────────────── §5–§8: the three routes ───────────────────────────
class PlanRoutesTest(TestCase):
    def setUp(self):
        self.user = User.objects.create_user('maintainer', 'f@t.com', 'pw')
        self.other = User.objects.create_user('mate', 'mate@t.com', 'pw')
        self.project = mkproject(name='P', owner=self.user, github_repo='o/r')
        self.conversation = _conv(self.project, self.user)
        self.message = _msg(self.conversation, DevToolsMessage.Role.ASSISTANT, PLAN_TEXT)
        self.plan = plans_mod.create_plan(
            self.project,
            self.conversation,
            message_id=str(self.message.id),
            title='Make it work',
            content=plans_core.plan_body(PLAN_TEXT),
        )
        self.client = Client()
        self.client.force_login(self.user)

    def _url(self, suffix=''):
        return f'/api/devtools/plans/{self.plan.message_id}/{suffix}?project_id={self.project.id}'

    def test_get_answers_the_shared_shape(self):
        resp = self.client.get(self._url())
        self.assertEqual(resp.status_code, 200)
        body = resp.json()
        # The LOCAL plane's field names, exactly — one pane parses both.
        self.assertEqual(
            set(body),
            {
                'message_id',
                'title',
                'content',
                'revision',
                'path',
                'degraded',
                'degraded_reason',
                'built',
                'updated_by',
            },
        )
        self.assertEqual(body['revision'], 1)
        self.assertFalse(body['built'])
        # Row-canonical constants: nothing is materialized, so nothing can degrade.
        self.assertIsNone(body['path'])
        self.assertFalse(body['degraded'])
        self.assertIsNone(body['degraded_reason'])
        # The metadata fence is plumbing for the card, not part of the document.
        self.assertNotIn('varic-plan', body['content'])

    def test_get_is_404_for_an_unknown_plan(self):
        resp = self.client.get(
            f'/api/devtools/plans/00000000-0000-0000-0000-000000000000/'
            f'?project_id={self.project.id}'
        )
        self.assertEqual(resp.status_code, 404)

    def test_put_saves_and_bumps_the_revision(self):
        resp = self.client.put(
            self._url(),
            data=json.dumps({'content': 'my edit', 'base_revision': 1}),
            content_type='application/json',
        )
        self.assertEqual(resp.status_code, 200)
        body = resp.json()
        self.assertEqual(body['content'], 'my edit')
        self.assertEqual(body['revision'], 2)
        self.assertEqual(body['updated_by'], 'f@t.com')

    def test_put_with_a_stale_revision_409s_carrying_the_current_bytes_and_the_name(self):
        """§6: 'mismatch → 409 with current bytes + updated_by ("Plan changed by X —
        reload")'. The body is what lets the pane recover from the SAME response instead of
        making a second request to find out what it lost to."""
        plans_mod.write_plan(
            self.project, self.plan.message_id, 'their edit', base_revision=1, user=self.other
        )
        resp = self.client.put(
            self._url(),
            data=json.dumps({'content': 'my edit', 'base_revision': 1}),
            content_type='application/json',
        )
        self.assertEqual(resp.status_code, 409)
        detail = resp.json()['detail']
        self.assertEqual(detail['reason'], 'stale_revision')
        self.assertIn('mate@t.com', detail['error'])
        self.assertEqual(detail['plan']['content'], 'their edit')
        self.assertEqual(detail['plan']['revision'], 2)
        self.assertEqual(detail['plan']['updated_by'], 'mate@t.com')
        # And the refused bytes went nowhere.
        self.assertEqual(
            plans_mod.read_plan(self.project, self.plan.message_id).content, 'their edit'
        )

    def test_there_is_no_force_flag(self):
        """An extra 'force' is IGNORED, never honoured. Overwrite-anyway is authority
        nobody granted: the teammate whose paragraph vanishes never consented, and the app
        cannot tell a deliberate override from someone clicking past a dialog."""
        plans_mod.write_plan(
            self.project, self.plan.message_id, 'their edit', base_revision=1, user=self.other
        )
        resp = self.client.put(
            self._url(),
            data=json.dumps({'content': 'mine', 'base_revision': 1, 'force': True}),
            content_type='application/json',
        )
        self.assertEqual(resp.status_code, 409)
        self.assertEqual(
            plans_mod.read_plan(self.project, self.plan.message_id).content, 'their edit'
        )

    def test_restore_returns_the_original_bytes_and_DOES_NOT_persist(self):
        """R140. Restore is free undo precisely because it writes nothing — the immutable
        copy is still in the assistant message, so there is no history to keep. A restore
        that silently persisted would be the one edit a user could not back out of by
        walking away."""
        plans_mod.write_plan(
            self.project, self.plan.message_id, 'my edit', base_revision=1, user=self.user
        )
        resp = self.client.post(self._url('restore/'))
        self.assertEqual(resp.status_code, 200)
        body = resp.json()
        self.assertEqual(body['content'], plans_core.plan_body(PLAN_TEXT))
        # UNCHANGED revision — the pane treats these as unsaved edits.
        self.assertEqual(body['revision'], 2)
        stored = plans_mod.read_plan(self.project, self.plan.message_id)
        self.assertEqual(stored.content, 'my edit')
        self.assertEqual(stored.revision, 2)

    def test_restore_is_422_when_the_original_is_gone(self):
        """Refusing by name beats writing the whole raw message — fence, prose and all —
        into a document the user believes is their plan."""
        self.message.content = 'the fence is gone now'
        self.message.save(update_fields=['content'])
        resp = self.client.post(self._url('restore/'))
        self.assertEqual(resp.status_code, 422)

    def test_restore_works_for_a_row_the_TIGHTENED_parser_would_now_refuse(self):
        """THE CLOUD TWIN, and it was missing — the fix landed on both planes and the test
        on neither of the cloud's, on the plane that actually serves customers.

        The parser used to coerce any truthy title (`str(x or '')`), so `{"title": 5}`
        minted a real row with a real document. Making both planes string-only was right,
        but restore re-parses the ORIGINAL MESSAGE and refused on `meta is None` — telling
        the user their plan "isn't in this conversation any more" while the row and the
        message were both still there. Restore needs the BODY, which `plan_body` returns
        regardless of whether the title decodes. (PR #451 review 7)"""
        legacy = (
            'Here is the plan.\n\n# Goal\n\nShip it.\n\n'
            '```varic-plan\n{"title": 5, "cited_files": []}\n```\n'
        )
        # the premise: the current parser refuses these bytes
        self.assertIsNone(plans_core.parse_plan_fence(legacy)[0])

        self.message.content = legacy
        self.message.save(update_fields=['content'])
        resp = self.client.post(self._url('restore/'))

        self.assertEqual(
            resp.status_code, 200, 'restore refused a row that exists and has a document'
        )
        self.assertIn('Ship it.', resp.json()['content'])
        self.assertNotIn('varic-plan', resp.json()['content'])

    def test_a_stranger_cannot_read_the_plan(self):
        client = Client()
        client.force_login(self.other)
        self.assertEqual(client.get(self._url()).status_code, 404)


if __name__ == '__main__':
    unittest.main()
