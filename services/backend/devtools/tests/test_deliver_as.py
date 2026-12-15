"""Push under a different name: GitHub refused a workstream's branch NAME, so the person
picks one GitHub accepts, the runner pushes the same commits under it, and the workstream
keeps that name. Retry delivery could only push the refused name again.

    infra/scripts/backend_tests_sqlite.sh devtools.tests.test_deliver_as
"""

import json
from datetime import date

from django.test import SimpleTestCase, tag

from .. import branch_naming
from ..models import DevToolsTicket, RunJob, RunSession
from .test_delivery_truth import PR, _Base

OLD = 'runner/feat/s1'
NEW = 'feat/UF-1234-add-height'
SAID = 'Branch name "runner/feat/s1" is not allowed.\n(pre-receive hook declined)'


@tag('desktop')
class TheRowSaysWhatGithubRefusedTests(_Base):
    def test_a_refused_name_carries_the_kind_githubs_words_and_the_name(self):
        job = self.job(self.ticket('S1-001'), 'failed', 'delivery', 'git push failed')
        RunJob.objects.filter(id=job.id).update(
            delivery_failure_kind='branch_refused', delivery_server_text=SAID
        )
        row = self.row('S1-001')
        self.assertEqual(row['delivery_failure_kind'], 'branch_refused')
        self.assertEqual(row['delivery_server_text'], SAID)
        self.assertEqual(row['delivery_tried_name'], OLD)
        self.assertEqual(row['delivery_pending_name'], '')

    def test_the_runners_completion_stores_them(self):
        job = self.job(self.ticket('S1-001', status='in_progress'), 'running')
        resp = self.runner(
            'post',
            f'/api/devtools/runner/jobs/{job.id}/complete/',
            {
                'status': 'failed',
                'error_kind': 'delivery',
                'error_message': 'git push failed',
                'delivery_failure_kind': 'branch_refused',
                'delivery_server_text': SAID,
            },
        )
        self.assertEqual(resp.status_code, 200, resp.content)
        job.refresh_from_db()
        self.assertEqual(
            (job.delivery_failure_kind, job.delivery_server_text), ('branch_refused', SAID)
        )


@tag('desktop')
class PushUnderADifferentNameTests(_Base):
    def setUp(self):
        super().setUp()
        self.failed = self.job(self.ticket('S1-001'), 'failed', 'delivery', 'git push failed')

    def post(self, path, **body):
        return self.client.post(
            f'/api/devtools/tickets/S1-001/{path}?project_id={self.project.id}',
            data=json.dumps({'branch': NEW, **body}),
            content_type='application/json',
        )

    def claim(self, caps='user-branch,deliver,deliver-as'):
        return self.runner('get', '/api/devtools/runner/next-merge-op/', caps=caps)

    def result(self, **body):
        return self.runner(
            'post',
            '/api/devtools/runner/merge-op-result/',
            {'stream_id': self.stream.id, 'op': 'deliver', **body},
        )

    def test_the_runner_is_handed_the_new_name_and_the_row_says_it_is_pushing(self):
        resp = self.post('deliver-as/')
        self.assertEqual(resp.status_code, 200, resp.content)
        self.assertEqual(resp.json()['delivery_pending_name'], NEW)
        op = self.claim().json()
        self.assertEqual((op['op'], op['base_branch'], op['deliver_as']), ('deliver', OLD, NEW))

    def test_delivered_the_workstream_and_its_tickets_take_the_name_and_stay_varics(self):
        DevToolsTicket.objects.filter(id='S1-001').update(runner_branch=OLD)
        self.post('deliver-as/', branch_template='{type}/UF-1234-{slug}')
        self.claim()
        self.assertEqual(
            self.result(outcome='delivered', pr_url=PR, delivered_as=NEW).status_code, 200
        )
        self.stream.refresh_from_db()
        self.assertEqual((self.stream.base_branch, self.stream.merge_state), (NEW, 'idle'))
        self.assertFalse(self.stream.user_owned_branch)
        self.assertEqual(self.stream.deliver_as, '')
        row = self.row('S1-001')
        self.assertEqual(
            (row['delivery_state'], row['runner_branch'], row['pr_url']), ('delivered', NEW, PR)
        )
        self.project.workspace.refresh_from_db()
        self.assertEqual(self.project.workspace.branch_template, '{type}/UF-1234-{slug}')
        # The name GitHub took carries a key: Naming now suggests requiring one.
        self.assertEqual(
            self.project.workspace.issue_key_suggestion,
            {'pattern': 'UF-\\d+', 'required_in': ['branch']},
        )

    def test_refused_again_the_name_and_pattern_are_kept_out(self):
        self.post('deliver-as/', branch_template='{type}/UF-1234-{slug}')
        self.claim()
        self.result(
            outcome='failed', note='refused', failure_kind='branch_refused', server_text='no'
        )
        self.stream.refresh_from_db()
        self.assertEqual((self.stream.base_branch, self.stream.merge_state), (OLD, 'idle'))
        self.project.workspace.refresh_from_db()
        self.assertEqual(self.project.workspace.branch_template, '')
        row = self.row('S1-001')
        self.assertEqual(
            (row['delivery_state'], row['delivery_failure_kind'], row['delivery_tried_name']),
            ('failed', 'branch_refused', NEW),
        )
        self.assertEqual(row['delivery_pending_name'], '')

    def test_an_open_pull_request_under_the_old_name_refuses_the_rename(self):
        RunJob.objects.filter(id=self.failed.id).update(pr_url='https://github.com/o/r/pull/12')
        DevToolsTicket.objects.filter(id='S1-001').update(status='done')
        self.job(self.ticket('S1-002'), 'failed', 'delivery', 'git push failed')
        resp = self.client.post(
            f'/api/devtools/tickets/S1-002/deliver-as/?project_id={self.project.id}',
            data=json.dumps({'branch': NEW}),
            content_type='application/json',
        )
        self.assertEqual(resp.status_code, 409)
        self.assertEqual(
            resp.json()['detail'],
            'This Workstream already has pull request #12 under the old name, so it can’t be '
            'renamed.',
        )

    def test_a_name_that_cannot_be_taken_is_refused_under_the_name_field(self):
        cases = {
            OLD: 'That’s the name GitHub just refused. Change it first.',
            'feat/UF 12': 'Git won’t accept “feat/UF 12” — a branch name can’t contain a space.',
        }
        for branch, detail in cases.items():
            resp = self.post('deliver-as/', branch=branch)
            self.assertEqual(resp.status_code, 422, branch)
            self.assertEqual(resp.json(), {'detail': detail, 'field': 'branch'})
        RunSession.objects.create(
            project=self.project, owner=self.user, auto_close=False, base_branch='feat/taken'
        )
        resp = self.post('deliver-as/', branch='feat/taken')
        self.assertEqual(resp.json()['detail'], 'Another Workstream already uses “feat/taken”.')

    def test_a_bad_pattern_is_refused_under_the_pattern_field(self):
        resp = self.post('deliver-as/', branch_template='{type}/{tikcet}')
        self.assertEqual(resp.status_code, 422)
        self.assertEqual(resp.json()['field'], 'branch_template')

    def test_a_second_push_while_one_is_running_is_refused(self):
        self.post('deliver-as/')
        self.assertEqual(self.post('deliver-as/', branch='feat/UF-2-x').status_code, 409)

    def test_the_check_suggests_a_pattern_and_warns_about_a_fixed_number(self):
        self.stream.name = 'Add height'
        self.stream.save(update_fields=['name'])
        out = self.post(
            'deliver-as/check/', branch=f'feat/UF-1234-add-height-s{self.stream.id}'
        ).json()
        self.assertTrue(out['valid'])
        self.assertEqual(out['suggested_template'], '{type}/UF-1234-{slug}-{id}')
        self.assertIn('“UF-1234” would be the same in every new Workstream', out['template_note'])
        self.assertTrue(out['template_preview']['valid'])
        self.assertEqual(out['template_preview']['rendered'], 'feat/UF-1234-checkout-redesign-s58')
        self.assertEqual(out['suggested_rule'], {'pattern': 'UF-\\d+', 'required_in': ['branch']})

    def test_the_check_previews_a_pattern_the_person_typed_and_says_when_a_name_is_refused(self):
        out = self.post('deliver-as/check/', branch=OLD, branch_template='fix/{slug}').json()
        self.assertEqual(
            (out['valid'], out['detail']),
            (False, 'That’s the name GitHub just refused. Change it first.'),
        )
        self.assertIsNone(out['suggested_template'])
        self.assertIsNone(out['suggested_rule'])
        self.assertEqual(out['template_preview']['rendered'], 'fix/checkout-redesign-s58')

    def test_retry_delivery_does_not_carry_a_stale_name(self):
        RunSession.objects.filter(id=self.stream.id).update(deliver_as='feat/stale')
        self.client.post(
            f'/api/devtools/tickets/S1-001/retry-delivery/?project_id={self.project.id}'
        )
        self.assertEqual(self.claim().json()['deliver_as'], '')


class DeriveTemplateTests(SimpleTestCase):
    VALUES = branch_naming.session_values(
        'Add height 70px and min-height 70px to the header', 's5', date(2026, 12, 11)
    )

    def test_the_workstreams_own_values_become_placeholders(self):
        self.assertEqual(
            branch_naming.derive_template(
                'feat/UF-1234-add-height-70px-and-min-height-70px-to-t', self.VALUES
            ),
            '{type}/UF-1234-{slug}',
        )

    def test_only_whole_tokens_and_type_only_first(self):
        self.assertEqual(
            branch_naming.derive_template('team/feat-s5/s55-2026-12-11', self.VALUES),
            'team/feat-{id}/s55-{date}',
        )

    def test_nothing_of_the_workstream_left_means_no_pattern(self):
        self.assertIsNone(branch_naming.derive_template('fix/UF-1-header', self.VALUES))

    def test_a_number_in_the_fixed_text_gets_its_sentence(self):
        self.assertIsNone(branch_naming.template_note('{type}/{slug}'))
        self.assertTrue(
            branch_naming.template_note('{type}/PSRE-77-{slug}').startswith('“PSRE-77”')
        )
