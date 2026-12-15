"""Push under a different name, the edges: who may save the pattern, a push that landed but
opened no pull request, a name someone else holds, a result that arrives late, and what a
runner may send.

    infra/scripts/backend_tests_sqlite.sh devtools.tests.test_deliver_as_rules
"""

import json
from datetime import date

from django.contrib.auth.models import User
from django.test import Client, SimpleTestCase, tag

from .. import branch_naming
from ..api import deliver_as as rename
from ..api import delivery
from ..models import DevToolsTicket, RunJob, RunSession, WorkspaceMembership
from .test_delivery_truth import PR, _Base

OLD = 'runner/feat/s1'
NEW = 'feat/UF-1234-add-height'


class _Rename(_Base):
    def setUp(self):
        super().setUp()
        self.failed = self.job(self.ticket('S1-001'), 'failed', 'delivery', 'git push failed')

    def post(self, path, client=None, **body):
        return (client or self.client).post(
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


@tag('desktop')
class OnlyAWorkspaceAdminSavesThePatternTests(_Rename):
    def setUp(self):
        super().setUp()
        member = User.objects.create_user('mem', 'm@t.com', 'pw')
        WorkspaceMembership.objects.create(
            workspace=self.project.workspace,
            user=member,
            role=WorkspaceMembership.Role.MEMBER,
            status=WorkspaceMembership.Status.ACTIVE,
        )
        self.member = Client()
        self.member.force_login(member)

    def test_the_check_tells_the_page_who_may_save_it(self):
        self.assertTrue(self.post('deliver-as/check/').json()['can_save_pattern'])
        self.assertFalse(
            self.post('deliver-as/check/', client=self.member).json()['can_save_pattern']
        )

    def test_a_member_may_push_but_not_send_a_pattern(self):
        resp = self.post('deliver-as/', client=self.member, branch_template='{type}/X-{slug}')
        self.assertEqual(resp.status_code, 403)
        self.assertEqual(resp.json()['detail'], rename.PATTERN_NOT_YOURS)
        self.assertEqual(self.post('deliver-as/', client=self.member).status_code, 200)
        self.project.workspace.refresh_from_db()
        self.assertEqual(self.project.workspace.branch_template, '')


@tag('desktop')
class PushedButNoPullRequestTests(_Rename):
    def test_the_workstream_takes_the_name_and_retry_opens_the_pr_from_it(self):
        DevToolsTicket.objects.filter(id='S1-001').update(runner_branch=OLD)
        self.post('deliver-as/', branch_template='{type}/UF-1234-{slug}')
        self.claim()
        self.result(
            outcome='failed',
            note='PR delivery produced no PR: x',
            failure_kind='pull_request',
            server_text='GraphQL: no',
            delivered_as=NEW,
        )
        self.stream.refresh_from_db()
        self.assertEqual(self.stream.base_branch, NEW)
        row = self.row('S1-001')
        self.assertEqual(
            (row['delivery_failure_kind'], row['delivery_tried_name'], row['runner_branch']),
            ('pull_request', '', NEW),
        )
        self.project.workspace.refresh_from_db()
        self.assertEqual(self.project.workspace.branch_template, '{type}/UF-1234-{slug}')
        resp = self.client.post(
            f'/api/devtools/tickets/S1-001/retry-delivery/?project_id={self.project.id}'
        )
        self.assertEqual(resp.status_code, 200, resp.content)
        op = self.claim().json()
        self.assertEqual((op['base_branch'], op['deliver_as']), (NEW, ''))

    def test_a_late_delivered_result_for_the_adopted_name_still_settles(self):
        self.post('deliver-as/')
        self.claim()
        self.result(outcome='failed', failure_kind='pull_request', delivered_as=NEW)
        self.result(outcome='delivered', pr_url=PR, delivered_as=NEW)
        self.assertEqual(self.row('S1-001')['delivery_state'], 'delivered')

    def test_a_late_result_for_some_other_name_is_dropped(self):
        self.result(outcome='delivered', pr_url=PR, delivered_as='feat/elsewhere')
        self.stream.refresh_from_db()
        self.assertEqual(self.stream.base_branch, OLD)
        self.assertEqual(self.row('S1-001')['delivery_state'], 'failed')


@tag('desktop')
class TakenNamesTests(_Rename):
    def test_a_name_another_workstream_is_pushing_as_is_taken(self):
        RunSession.objects.create(
            project=self.project,
            owner=self.user,
            auto_close=False,
            name='Other',
            base_branch='runner/feat/s2',
            merge_state='delivering',
            deliver_as=NEW,
        )
        resp = self.post('deliver-as/')
        self.assertEqual(resp.status_code, 422)
        self.assertEqual(resp.json()['detail'], f'Another Workstream already uses “{NEW}”.')

    def test_a_name_github_already_has_is_not_offered_again(self):
        self.post('deliver-as/')
        self.claim()
        said = f'GitHub already has a branch named {NEW}. Pick another name.'
        self.result(outcome='failed', note=said, failure_kind='name_taken')
        row = self.row('S1-001')
        self.assertEqual(
            (row['delivery_failure_kind'], row['delivery_tried_name'], row['delivery_note']),
            ('name_taken', NEW, said),
        )
        resp = self.post('deliver-as/')
        self.assertEqual(resp.json()['detail'], 'That name is already taken. Change it first.')

    def test_this_workstreams_own_number_may_end_the_name(self):
        self.project.workspace.branch_template = '{type}/{slug}-{id}'
        self.project.workspace.save(update_fields=['branch_template'])
        own = f'feat/UF-1234-add-height-s{self.stream.id}'
        self.assertEqual(self.post('deliver-as/', branch=own).status_code, 200)

    def test_another_workstreams_number_is_still_refused_in_words(self):
        self.project.workspace.branch_template = '{type}/{slug}-{id}'
        self.project.workspace.save(update_fields=['branch_template'])
        other = f'feat/UF-1234-add-height-s{self.stream.id + 40}'
        resp = self.post('deliver-as/', branch=other)
        self.assertEqual(resp.status_code, 422)
        self.assertEqual(resp.json()['detail'], rename.LOOKS_MINTED.format(branch=other))


@tag('desktop')
class WhenARenameMustWaitTests(_Rename):
    def test_a_ticket_running_in_the_workstream_refuses_it_in_the_check_and_the_push(self):
        self.job(self.ticket('S1-002', status='in_progress'), 'running')
        self.assertEqual(self.post('deliver-as/').status_code, 409)
        self.assertEqual(self.post('deliver-as/').json()['detail'], rename.WAIT_FOR_RUN)
        out = self.post('deliver-as/check/').json()
        self.assertEqual((out['valid'], out['detail']), (False, rename.WAIT_FOR_RUN))

    def test_the_check_refuses_a_branch_the_person_chose(self):
        RunSession.objects.filter(id=self.stream.id).update(user_owned_branch=True)
        out = self.post('deliver-as/check/').json()
        self.assertEqual((out['valid'], out['detail']), (False, rename.USER_OWNED))

    def test_queueing_clears_an_earlier_operations_note(self):
        RunSession.objects.filter(id=self.stream.id).update(merge_note='The last sync failed.')
        self.post('deliver-as/')
        self.stream.refresh_from_db()
        self.assertEqual(self.stream.merge_note, '')

    def test_an_old_runner_polling_first_leaves_the_rename_for_a_capable_one(self):
        self.post('deliver-as/')
        self.assertEqual(self.claim(caps='user-branch,deliver').status_code, 204)
        self.stream.refresh_from_db()
        self.assertEqual((self.stream.merge_state, self.stream.deliver_as), ('delivering', NEW))
        self.assertEqual(self.stream.merge_note, delivery.TOO_OLD)
        self.assertEqual(self.claim().json()['deliver_as'], NEW)
        self.result(outcome='delivered', pr_url=PR, delivered_as=NEW)
        self.stream.refresh_from_db()
        self.assertEqual((self.stream.merge_note, self.stream.base_branch), ('', NEW))


@tag('desktop')
class WhatARunnerSendsIsBoundedTests(_Rename):
    def test_an_unknown_kind_is_other_and_long_text_is_cut(self):
        self.post('deliver-as/')
        self.claim()
        self.result(outcome='failed', note='x', failure_kind='k' * 80, server_text='y' * 9000)
        job = RunJob.objects.get(id=self.failed.id)
        self.assertEqual(job.delivery_failure_kind, 'other')
        self.assertLessEqual(len(job.delivery_server_text), delivery.SERVER_TEXT_MAX)


class DeriveTemplateTypeTests(SimpleTestCase):
    def test_the_type_segment_is_never_the_slug(self):
        values = branch_naming.session_values('Fix', 's5', date(2026, 12, 11))
        self.assertEqual(
            branch_naming.derive_template('fix/UF-1-fix', values), '{type}/UF-1-{slug}'
        )
