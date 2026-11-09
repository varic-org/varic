"""Ask-back: DORMANT, and these tests are what keep the machinery honest.

⚠️ **NOTHING IN THE ARC CALLS THIS.** `ask_questions` was removed 2026-08-25
(POINTER_REBUILD_PLAN §5.1) — no client ever declared `answer_questions` — and since
2026-08-27 (EVIDENCE_THROUGH_PLAN) there is no resolver to produce a class-C mark to ask
about at all: every mark rides the evidence objective and its outcome lives in the
ledger. The MACHINERY is kept on purpose — the model, the endpoint, the picture rules
and the amends-the-same-PR mechanism — because nothing is decided until the result is in,
and the ledger may yet show "could not place" is common enough to need a real answer
channel. `ask_about()` below drives the kept path by hand.

The three consequences of plan §8.4 (**the designer has left**) still hold and are still
pinned: picture-based multiple choice or nothing, no free-text path anywhere, and a park
with no lease and no TTL.

DB-GATED: needs Postgres.

Run:
    infra/scripts/backend_tests.sh devtools.tests.test_extension_askback
"""

import os
from types import SimpleNamespace

import django

os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'config.settings')
django.setup()

from resolver_core import parse_packet

from devtools.extension import arc as extension_arc
from devtools.extension import questions as extension_questions
from devtools.models import DevToolsTicket, ExtensionQuestion, ExtensionVerdict
from devtools.schemas import ExtensionAnswerIn, ExtensionQuestionOut
from devtools.tests.test_extension_arc import ArcTestCase, entry, packet

CAN_ANSWER = ('region', 'answer_questions')

#: The three capabilities the client actually declares today. `answer_questions` is not
#: among them, and `packetDraft.ts` says why: declaring it would park a build behind a UI
#: that does not exist.
REAL_CLIENT = ('devtools_diff', 'recapture', 'region')


def _no_verdict():
    """The shape `build_question` reads off a resolution, with nothing in it — there is
    no resolver to have produced one, and the question machinery must not need one."""
    return SimpleNamespace(verdict=SimpleNamespace(candidates=[]))


def ask_about(build, entry_id='e_1', route_id='r_0'):
    """Open a question exactly as the removed `ask_questions` step did."""
    parsed = parse_packet(build.packet)
    entry_obj = next(e for e in parsed.entries if e.entry_id == entry_id)
    return extension_questions.open_question(build, entry_obj, _no_verdict(), route_id)


def ink_packet(**over):
    """A region mark over two elements, with two DISTINCT crops so a picture question is
    possible."""
    return packet(
        [entry('e_1', ['t_1', 't_2'], mode='region', intent={'kind': 'ink'})],
        ['t_1', 't_2'],
        **{'capabilities': CAN_ANSWER, **over},
    )


class PictureQuestionTests(ArcTestCase):
    def test_a_question_is_picture_based_and_has_no_free_text_path(self):
        build = self.build_with(ink_packet())
        question = ask_about(build)

        self.assertEqual(question.status, ExtensionQuestion.Status.OPEN)
        self.assertGreaterEqual(len(question.options), 2)
        for option in question.options:
            preview = option['preview']
            self.assertIn(preview['asset_id'], {a['asset_id'] for a in build.packet['assets']})
            self.assertTrue(preview['target_id'])
            self.assertTrue(option['label'])
        # NO FREE TEXT: not on the model, not on the response, not on the way back in.
        self.assertFalse(hasattr(question, 'answer_text'))
        self.assertNotIn('other', ExtensionQuestionOut.model_fields)
        self.assertEqual(set(ExtensionAnswerIn.model_fields), {'option_id'})

    def test_two_options_showing_the_same_picture_are_refused(self):
        body = ink_packet()
        body['targets']['t_2']['crop_asset_id'] = body['targets']['t_1']['crop_asset_id']
        build = self.build_with(body)
        question = ask_about(build)
        self.assertEqual(question.status, ExtensionQuestion.Status.UNDELIVERABLE)
        self.assertIn('no picture', question.undeliverable_reason)

    def test_a_mark_with_no_crop_at_all_is_reported_not_asked(self):
        build = self.build_with(ink_packet(assets=[]))
        question = ask_about(build)
        self.assertEqual(question.status, ExtensionQuestion.Status.UNDELIVERABLE)


class CapabilityGateTests(ArcTestCase):
    def test_the_arc_asks_nothing_whatever_the_capabilities_say(self):
        """The live path: every mark rides the envelope; no question rows are born."""
        build = self.build_with(ink_packet())
        self.assertFalse(ExtensionQuestion.objects.filter(build=build).exists())
        row = ExtensionVerdict.objects.get(build=build)
        self.assertEqual(row.decision, ExtensionVerdict.Decision.PENDING)
        self.assertTrue(row.ticket_id)

    def test_asking_a_real_install_would_be_undeliverable(self):
        """The record of WHY the step was removed rather than fixed: even driven by
        hand, the machinery refuses to build a question for the shipped client."""
        build = self.build_with(ink_packet(capabilities=REAL_CLIENT))
        question = ask_about(build)
        self.assertEqual(question.status, ExtensionQuestion.Status.UNDELIVERABLE)
        self.assertEqual(question.options, [])
        self.assertIn('answer_questions', question.undeliverable_reason)

    def test_can_deliver_reads_the_packet_rather_than_assuming(self):
        self.assertFalse(extension_questions.can_deliver({'capabilities': ['region']}))
        self.assertFalse(extension_questions.can_deliver({}))
        self.assertTrue(extension_questions.can_deliver({'capabilities': list(CAN_ANSWER)}))


class GateParkTests(ArcTestCase):
    def test_the_question_park_has_no_lease_no_expiry_and_no_ttl(self):
        """A human gate may wait forever BY DESIGN; it is the `launch_run` park the
        2-hour reaper kills. This is what stops someone giving it a deadline."""
        build = self.build_with(ink_packet())
        columns = {f.name for f in ExtensionQuestion._meta.get_fields()}
        for deadline in ('expires_at', 'lease_expires_at', 'ttl', 'deadline', 'started_at'):
            self.assertNotIn(deadline, columns)
        question = ask_about(build)
        self.assertEqual(question.on_no_answer, ExtensionQuestion.OnNoAnswer.SKIP_AND_REPORT)

    def test_the_coding_run_is_not_what_is_waiting(self):
        """An open question must never hold the envelope: the build is DONE and its one
        ticket QUEUED while the question stands open."""
        build = self.build_with(ink_packet())
        question = ask_about(build)
        self.assertEqual(question.status, ExtensionQuestion.Status.OPEN)
        self.assertEqual(build.status, 'done')
        queued = DevToolsTicket.objects.filter(project=self.project)
        self.assertEqual([t.status for t in queued], [DevToolsTicket.Status.QUEUED])


class AnswerAmendsTheSamePrTests(ArcTestCase):
    def _answered(self):
        build = self.build_with(ink_packet())
        question = ask_about(build)
        extension_arc.answer_question(question, question.options[1]['id'], self.user)
        question.refresh_from_db()
        build.refresh_from_db()
        return build, question

    def test_an_answer_adds_one_ticket_to_the_same_stream(self):
        build, question = self._answered()
        self.assertEqual(question.status, ExtensionQuestion.Status.ANSWERED)
        ticket = DevToolsTicket.objects.get(id=question.amend_ticket_id)
        # SAME stream ⇒ same branch ⇒ same PR: the envelope plus exactly one amend.
        self.assertEqual(ticket.stream_id, build.stream_id)
        self.assertEqual(ticket.status, DevToolsTicket.Status.QUEUED)
        self.assertEqual(DevToolsTicket.objects.filter(stream_id=build.stream_id).count(), 2)
        self.assertIn(question.question_id, ticket.what_to_do)
        # The amend carries the SAME contract the envelope does: the trailer rule.
        self.assertIn('Varic-Mark: e_1', ticket.what_to_do)

    def test_the_answer_is_a_labeled_training_example(self):
        build, question = self._answered()
        row = ExtensionVerdict.objects.get(build=build)
        self.assertTrue(row.human_agreed)
        self.assertEqual(row.ticket_id, question.amend_ticket_id)

    def test_answering_twice_is_refused(self):
        build, question = self._answered()
        with self.assertRaises(ValueError):
            extension_arc.answer_question(question, question.options[0]['id'], self.user)
        self.assertEqual(DevToolsTicket.objects.filter(stream_id=build.stream_id).count(), 2)

    def test_an_unknown_option_is_refused(self):
        build = self.build_with(ink_packet())
        question = ask_about(build)
        with self.assertRaises(ValueError):
            extension_arc.answer_question(question, 'o_nope', self.user)


class QuestionApiTests(ArcTestCase):
    """The round trip over HTTP, on the extension's own token."""

    def setUp(self):
        super().setUp()
        from devtools.models import ExtensionToken, ProjectSiteOrigin

        ProjectSiteOrigin.objects.create(
            project=self.project, origin='https://app.customer.com', created_by=self.user
        )
        _, self.token = ExtensionToken.mint(self.user, 'Work Chrome')
        self.build = self.build_with(ink_packet())
        self.question = ask_about(self.build)

    def _headers(self):
        return {'HTTP_AUTHORIZATION': f'Bearer {self.token}'}

    def _url(self, suffix=''):
        return f'/api/devtools/extension/builds/{self.build.build_id}/questions/{suffix}'

    def test_listing_includes_undeliverable_ones(self):
        response = self.client.get(self._url(), **self._headers())
        self.assertEqual(response.status_code, 200)
        rows = response.json()
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]['question_id'], self.question.question_id)
        self.assertTrue(rows[0]['options'][0]['preview']['asset_id'])
        self.assertEqual(rows[0]['on_no_answer'], 'skip_and_report')

    def test_answering_over_http_amends_the_same_pr(self):
        option = self.question.options[0]['id']
        response = self.client.post(
            self._url(f'{self.question.question_id}/answer/'),
            data={'option_id': option},
            content_type='application/json',
            **self._headers(),
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()['status'], 'answered')
        ticket = DevToolsTicket.objects.get(id=response.json()['amend_ticket_id'])
        self.build.refresh_from_db()
        self.assertEqual(ticket.stream_id, self.build.stream_id)

    def test_answering_twice_is_a_409(self):
        url = self._url(f'{self.question.question_id}/answer/')
        payload = {'option_id': self.question.options[0]['id']}
        self.client.post(url, data=payload, content_type='application/json', **self._headers())
        again = self.client.post(
            url, data=payload, content_type='application/json', **self._headers()
        )
        self.assertEqual(again.status_code, 409)

    def test_another_users_build_is_a_404_never_a_403(self):
        from django.contrib.auth.models import User as DjangoUser

        from devtools.models import ExtensionToken

        stranger = DjangoUser.objects.create(username='stranger')
        _, token = ExtensionToken.mint(stranger, 'Other Chrome')
        response = self.client.get(self._url(), HTTP_AUTHORIZATION=f'Bearer {token}')
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json(), [])
