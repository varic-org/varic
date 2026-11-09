"""The ledger's second half: the run reported, and every audit surface follows.

`record_mark_results` is the ONLY writer of the outcome states (EVIDENCE_THROUGH_PLAN
§4): `placed` (+ the trailer-matched commit sha), `could_not_place` (+ the agent's own
reason), and the flip of anything still pending to `no_outcome` — the visible state for
"the run finished without reporting this mark", which is a bug surfaced rather than a
mark swallowed. After stamping it recomposes `pr_body` and restamps the audit note, so
the PR text and the panel poll always describe the ledger as it now stands.

DB-GATED: Django TestCases needing Postgres.

Run:
    infra/scripts/backend_tests.sh devtools.tests.test_extension_ledger
"""

import os

import django

os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'config.settings')
django.setup()

from devtools.extension import verdicts as extension_verdicts
from devtools.models import DevToolsTicket, ExtensionToken, ExtensionVerdict
from devtools.tests.test_extension_arc import ArcTestCase, entry, packet


class RecordMarkResultsTests(ArcTestCase):
    def _build(self):
        return self.build_with(
            packet([entry('e_1', ['t_1']), entry('e_2', ['t_2'])], ['t_1', 't_2'])
        )

    def test_placed_and_could_not_place_are_stamped_from_the_contract_shape(self):
        build = self._build()
        out = extension_verdicts.record_mark_results(
            build,
            [
                {'key': 'e_1', 'outcome': 'placed', 'sha': 'abc1234'},
                {'key': 'e_2', 'outcome': 'could_not_place', 'reason': 'no such text in repo'},
            ],
        )
        self.assertEqual(out, {'placed': 1, 'could_not_place': 1, 'no_outcome': 0, 'ignored': 0})
        placed = ExtensionVerdict.objects.get(build=build, entry_id='e_1')
        self.assertEqual(placed.decision, ExtensionVerdict.Decision.PLACED)
        self.assertEqual(placed.commit_sha, 'abc1234')
        failed = ExtensionVerdict.objects.get(build=build, entry_id='e_2')
        self.assertEqual(failed.decision, ExtensionVerdict.Decision.COULD_NOT_PLACE)
        self.assertEqual(failed.outcome_reason, 'no such text in repo')

    def test_an_unreported_mark_becomes_no_outcome_with_the_stated_reason(self):
        build = self._build()
        extension_verdicts.record_mark_results(
            build, [{'key': 'e_1', 'outcome': 'placed', 'sha': 'abc1234'}]
        )
        row = ExtensionVerdict.objects.get(build=build, entry_id='e_2')
        self.assertEqual(row.decision, ExtensionVerdict.Decision.NO_OUTCOME)
        self.assertEqual(row.outcome_reason, extension_verdicts.NO_OUTCOME_REASON)

    def test_hostile_results_are_counted_ignored_and_change_nothing(self):
        build = self._build()
        out = extension_verdicts.record_mark_results(
            build,
            [
                'not-a-dict',
                {'key': 'e_ghost', 'outcome': 'placed'},
                {'key': 'e_1', 'outcome': 'shrugged'},
                None,
            ],
        )
        self.assertEqual(out['ignored'], 4)
        # Nothing was reported, so everything pending flips to no_outcome — visibly.
        self.assertEqual(out['no_outcome'], 2)

    def test_the_pr_body_is_recomposed_from_the_settled_ledger(self):
        build = self._build()
        extension_verdicts.record_mark_results(
            build,
            [
                {'key': 'e_1', 'outcome': 'placed', 'sha': 'abc1234'},
                {'key': 'e_2', 'outcome': 'could_not_place', 'reason': 'no such text in repo'},
            ],
        )
        build.refresh_from_db()
        self.assertIn('abc1234', build.pr_body)
        self.assertIn('no such text in repo', build.pr_body)
        self.assertNotIn('awaiting the run', build.pr_body)

    def test_the_audit_note_on_the_envelope_is_restamped(self):
        build = self._build()
        extension_verdicts.record_mark_results(
            build, [{'key': 'e_1', 'outcome': 'placed', 'sha': 'abc1234'}]
        )
        notes = DevToolsTicket.objects.get(id=f'EXT-{build.build_id}').notes
        self.assertIn('abc1234', notes)
        self.assertEqual(
            notes.count('PULL REQUEST DESCRIPTION (Varic extension build)'),
            1,
            'restamping appended a second audit note instead of replacing the first',
        )

    def test_a_second_report_settles_only_what_it_names(self):
        """Results can arrive again (a retried completion). A later report must not
        resurrect pendings that no longer exist or clobber unnamed rows."""
        build = self._build()
        extension_verdicts.record_mark_results(
            build, [{'key': 'e_1', 'outcome': 'placed', 'sha': 'abc1234'}]
        )
        extension_verdicts.record_mark_results(
            build, [{'key': 'e_2', 'outcome': 'placed', 'sha': 'def5678'}]
        )
        states = {r.entry_id: r for r in ExtensionVerdict.objects.filter(build=build)}
        self.assertEqual(states['e_1'].decision, ExtensionVerdict.Decision.PLACED)
        self.assertEqual(states['e_1'].commit_sha, 'abc1234')
        self.assertEqual(states['e_2'].decision, ExtensionVerdict.Decision.PLACED)


class FindBuildForStreamTests(ArcTestCase):
    def test_the_stream_answers_with_its_build(self):
        build = self.build_with(packet([entry('e_1', ['t_1'])], ['t_1']))
        self.assertEqual(extension_verdicts.find_build_for_stream(build.stream_id).pk, build.pk)

    def test_no_stream_is_no_build_not_an_error(self):
        self.assertIsNone(extension_verdicts.find_build_for_stream(None))
        self.assertIsNone(extension_verdicts.find_build_for_stream(999999))


class StatusPollMarksTests(ArcTestCase):
    def _build(self):
        return self.build_with(
            packet(
                [entry('e_1', ['t_1'], note='make the title bigger'), entry('e_2', ['t_2'])],
                ['t_1', 't_2'],
            )
        )

    def test_marks_for_status_renders_the_ledger(self):
        build = self._build()
        extension_verdicts.record_mark_results(
            build, [{'key': 'e_1', 'outcome': 'placed', 'sha': 'abc1234'}]
        )
        marks = extension_verdicts.marks_for_status(build)
        self.assertEqual([m['key'] for m in marks], ['e_1', 'e_2'])
        first = marks[0]
        self.assertEqual(first['outcome'], 'placed')
        self.assertEqual(first['commit'], 'abc1234')
        self.assertEqual(first['label'], 'make the title bigger')
        second = marks[1]
        self.assertEqual(second['outcome'], 'no_outcome')
        self.assertEqual(second['reason'], extension_verdicts.NO_OUTCOME_REASON)

    def test_the_label_is_truncated_to_80_chars(self):
        build = self.build_with(packet([entry('e_1', ['t_1'], note='x' * 300)], ['t_1']))
        (mark,) = extension_verdicts.marks_for_status(build)
        self.assertEqual(len(mark['label']), 80)

    def test_the_poll_payload_carries_the_marks_field(self):
        """Additive on the ninja Schema: an old client ignores it, the panel renders it."""
        build = self._build()
        _row, token = ExtensionToken.mint(self.user, 'Work Chrome')
        resp = self.client.get(
            f'/api/devtools/extension/builds/{build.build_id}/',
            HTTP_AUTHORIZATION=f'Bearer {token}',
        )
        self.assertEqual(resp.status_code, 200, resp.content)
        body = resp.json()
        self.assertEqual(
            body['marks'],
            [
                {
                    'key': 'e_1',
                    'mode': 'element',
                    'label': 'make the title bigger',
                    'outcome': 'pending',
                    'reason': '',
                    'commit': '',
                },
                {
                    'key': 'e_2',
                    'mode': 'element',
                    'label': 'tighter',
                    'outcome': 'pending',
                    'reason': '',
                    'commit': '',
                },
            ],
        )
