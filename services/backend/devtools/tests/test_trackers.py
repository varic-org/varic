"""Issue keys, phase 3: a connected tracker reads and creates issues for a workstream, and
says the pull request on its issue once. Never a search, never a status change; a tracker
that is down never blocks a workstream.

The per-tracker op mapping is pinned in `integrations/tracker/tests`; this file pins the
plane: what is connected, what creating a workstream does with it, and the write-back.
"""

import time
from unittest import mock

from django.contrib.auth.models import User
from django.test import TestCase, tag

from agentbuilder.models import Connection
from integrations.tracker import tracker_for
from integrations.tracker._fakes import jira_server

from .. import trackers
from ..factories import mkproject
from ..models import IssueLink, RunSession

JIRA = tracker_for('jira')
PR = 'https://github.com/o/r/pull/7'


def _epic(a):
    return {
        'key': a['issueIdOrKey'],
        'fields': {'summary': 'Checkout', 'issuetype': {'name': 'Epic'}},
    }


@tag('desktop')
class TrackerCase(TestCase):
    def setUp(self):
        self.user = User.objects.create_user('tr_user', 'tr@test.com', 'pw')
        self.project = mkproject(name='X', github_repo='o/r', owner=self.user)
        self.ws = self.project.workspace
        self.client.force_login(self.user)
        self.server = jira_server()
        self.connected = [JIRA]
        for target, fake in (
            ('available', lambda ws, project=None: self.connected),
            ('_credentials', lambda t, project, workspace=None: {}),
            ('_with', lambda t, creds, scope, fn, timeout=None: fn(self.server)),
        ):
            p = mock.patch.object(trackers, target, fake)
            p.start()
            self.addCleanup(p.stop)
        self.ws.issue_tracker, self.ws.issue_tracker_scope = 'jira', 'UF'
        self.ws.branch_template = '{type}/{ticket}-{slug}'
        self.ws.save()

    def create(self, name='Login fix', **extra):
        with mock.patch('core.background.submit') as submit:
            r = self.client.post(f'/api/devtools/streams/?project_id={self.project.id}',
                                 data={'name': name, **extra}, content_type='application/json')  # fmt: skip
        self.assertEqual(r.status_code, 200, r.content)
        self.submitted = submit
        return r.json()

    def tools(self):
        return [name for name, _ in self.server.calls]


@tag('desktop')
class ConnectedTrackers(TestCase):
    def setUp(self):
        self.user = User.objects.create_user('tc_user', 'tc@test.com', 'pw')
        self.project = mkproject(name='X', github_repo='o/r', owner=self.user)

    def test_a_tracker_is_available_once_its_preset_is_connected(self):
        with mock.patch.object(trackers, '_github_token', return_value=''):
            self.assertEqual(trackers.available(self.project.workspace, self.project), [])
            Connection.objects.create(
                project=self.project, owner=self.user, integration='http', name='Atlassian',
                public_config={'transport': 'http', 'url': 'https://mcp.atlassian.com/v2/mcp',
                               'preset': 'atlassian'},
            )  # fmt: skip
            self.assertEqual(
                [t.id for t in trackers.available(self.project.workspace, self.project)], ['jira']
            )
            source = trackers._credentials(JIRA, self.project)['source']
        self.assertEqual(source['url'], 'https://mcp.atlassian.com/v2/mcp')

    def test_github_issues_ride_the_github_connection(self):
        with mock.patch.object(trackers, '_github_token', return_value='gh'):
            ids = [t.id for t in trackers.available(self.project.workspace, self.project)]
        self.assertEqual(ids, ['github_issues'])


class NamingPicksTheTracker(TrackerCase):
    def put(self, **fields):
        return self.client.put(f'/api/devtools/workspaces/{self.ws.id}/naming/', data=fields,
                               content_type='application/json')  # fmt: skip

    def test_naming_lists_the_connected_trackers_and_stores_the_pick(self):
        body = self.put(issue_tracker='jira', issue_tracker_scope=' UF ').json()
        self.assertEqual((body['issue_tracker'], body['issue_tracker_scope']), ('jira', 'UF'))
        self.assertEqual([t['id'] for t in body['trackers']], ['jira'])
        self.assertEqual(body['trackers'][0]['ops'], ['get', 'create', 'create_child', 'comment'])

    def test_a_tracker_that_is_not_connected_is_refused(self):
        self.connected = []
        r = self.put(issue_tracker='jira', issue_tracker_scope='UF')
        self.assertEqual(r.status_code, 422, r.content)

    def test_a_jira_pick_needs_its_project_key(self):
        self.assertEqual(self.put(issue_tracker='jira').status_code, 422)

    def test_the_dialog_learns_whether_it_may_offer_create(self):
        url = f'/api/devtools/issue-tracker/?project_id={self.project.id}'
        self.assertEqual(
            self.client.get(url).json(),
            {'tracker': {'name': 'Jira', 'can_create': True}, 'required': False},
        )
        self.connected = []
        self.assertEqual(self.client.get(url).json(), {'tracker': None, 'required': False})


class CreatingAWorkstream(TrackerCase):
    def test_create_one_makes_varics_issue_and_names_the_branch_after_it(self):
        body = self.create(create_issue=True)
        self.assertEqual(body['base_branch'], 'fix/UF-77-login-fix')
        self.assertEqual(body['issue']['key'], 'UF-77')
        self.assertEqual(body['issue']['url'], 'https://acme.atlassian.net/browse/UF-77')
        self.assertEqual(body['notice'], '')
        link = IssueLink.objects.get(key='UF-77')
        self.assertTrue(link.created_by_varic)
        self.assertEqual(link.tracker, 'jira')
        args = dict(self.server.calls)['createJiraIssue']
        self.assertEqual((args['projectKey'], args['summary']), ('UF', 'Login fix'))
        self.assertTrue(args['description'].endswith('Created by Varic'))

    def test_a_typed_key_brings_its_title(self):
        body = self.create(issue_key='UF-5')
        self.assertEqual(body['issue']['title'], 'Title of UF-5')
        self.assertEqual(body['base_branch'], 'fix/UF-5-login-fix')
        self.assertFalse(IssueLink.objects.get(key='UF-5').created_by_varic)
        self.assertNotIn('createJiraIssue', self.tools())

    def test_an_epic_gets_a_child_the_workstream_implements(self):
        self.server = jira_server(getJiraIssue=(('cloudId', 'issueIdOrKey'), _epic))
        body = self.create(issue_key='UF-1')
        self.assertEqual(body['issue']['key'], 'UF-77')
        self.assertEqual(body['base_branch'], 'fix/UF-77-login-fix')
        args = dict(self.server.calls)['createJiraIssue']
        self.assertEqual((args['parent'], args['issueType']), ('UF-1', 'Task'))
        stream = RunSession.objects.get(pk=body['id'])
        roles = {lk.role: (lk.key, lk.created_by_varic) for lk in stream.issue_links.all()}
        self.assertEqual(roles, {'implements': ('UF-77', True), 'parent': ('UF-1', False)})

    def test_a_tracker_outage_never_blocks_the_workstream(self):
        self.server = jira_server(getJiraIssue=(('cloudId', 'issueIdOrKey'), RuntimeError('down')))
        body = self.create(issue_key='UF-5')
        self.assertEqual(body['issue']['key'], 'UF-5')
        self.assertEqual(body['base_branch'], 'fix/UF-5-login-fix')
        self.assertIn('Couldn’t check UF-5 in Jira', body['notice'])
        self.assertEqual(IssueLink.objects.get(key='UF-5').tracker, 'jira')

    def test_a_failed_create_creates_nothing_and_says_so(self):
        self.server = jira_server(createJiraIssue=((), RuntimeError('no permission')))
        r = self.client.post(f'/api/devtools/streams/?project_id={self.project.id}',
                             data={'name': 'Login fix', 'create_issue': True},
                             content_type='application/json')  # fmt: skip
        self.assertEqual(r.status_code, 502, r.content)
        self.assertIn('Nothing was created', r.json()['detail'])
        self.assertFalse(RunSession.objects.exists())

    def test_the_tracker_is_asked_before_the_workstream_exists(self):
        seen, props = [], ('cloudId', 'projectKey', 'issueType', 'summary', 'description')

        def create(a):
            seen.append(RunSession.objects.count())
            return {'key': 'UF-77'}

        self.server = jira_server(createJiraIssue=(props, create))
        self.create(create_issue=True)
        self.assertEqual(seen, [0])

    def test_a_tracker_that_hangs_is_waited_on_for_a_bound_only(self):
        self.server = jira_server(
            getJiraIssue=(('cloudId', 'issueIdOrKey'), lambda a: time.sleep(1))
        )
        with mock.patch.object(trackers, 'LOOKUP_SECONDS', 0.05):
            started = time.monotonic()
            with self.captureOnCommitCallbacks(execute=False) as later:
                body = self.create(issue_key='UF-5')
        self.assertLess(time.monotonic() - started, 0.9)
        self.assertEqual(body['issue']['key'], 'UF-5')
        self.assertEqual(len(later), 1)  # the title, fetched again off the request

    def test_no_tracker_chosen_means_no_tracker_call(self):
        self.ws.issue_tracker = ''
        self.ws.save()
        body = self.create(issue_key='UF-5', create_issue=True)
        self.assertEqual((body['issue']['key'], body['notice']), ('UF-5', ''))
        self.assertEqual(self.server.calls, [])


class TitleFetch(TrackerCase):
    def test_the_title_is_fetched_later_when_the_tracker_was_slow(self):
        stream = RunSession.objects.create(owner=self.user, project=self.project, name='S')
        link = IssueLink.objects.create(session=stream, key='UF-5', tracker='jira')
        trackers.fetch_title(link.pk)
        self.assertEqual(IssueLink.objects.get(pk=link.pk).title, 'Title of UF-5')


class WriteBack(TrackerCase):
    def setUp(self):
        super().setUp()
        self.stream = RunSession.objects.create(owner=self.user, project=self.project, name='S')
        self.link = IssueLink.objects.create(session=self.stream, key='UF-5', tracker='jira')

    def comments(self):
        return [a for name, a in self.server.calls if name == 'addOrEditJiraIssueComment']

    def test_the_pull_request_is_said_once_however_often_it_is_replayed(self):
        self.assertTrue(trackers.write_back(self.stream.id, PR))
        self.assertFalse(trackers.write_back(self.stream.id, PR))
        self.assertEqual([c['commentBody'] for c in self.comments()], [f'Pull request: {PR}'])
        self.assertEqual(IssueLink.objects.get(pk=self.link.pk).writeback, PR)

    def test_only_a_comment_is_written_never_a_status(self):
        trackers.write_back(self.stream.id, PR)
        self.assertEqual(
            set(self.tools()), {'getAccessibleAtlassianResources', 'addOrEditJiraIssueComment'}
        )

    def test_a_refused_comment_is_tried_again_next_time(self):
        self.server = jira_server(addOrEditJiraIssueComment=((), RuntimeError('down')))
        self.assertFalse(trackers.write_back(self.stream.id, PR))
        self.assertEqual(IssueLink.objects.get(pk=self.link.pk).writeback, '')

    def test_after_pr_submits_off_the_request_only_while_unsaid(self):
        with (
            mock.patch('core.background.submit') as submit,
            self.captureOnCommitCallbacks(execute=True),
        ):
            trackers.after_pr(self.stream.id, PR)
        submit.assert_called_once()
        IssueLink.objects.filter(pk=self.link.pk).update(writeback=PR)
        with (
            mock.patch('core.background.submit') as submit,
            self.captureOnCommitCallbacks(execute=True),
        ):
            trackers.after_pr(self.stream.id, PR)
        submit.assert_not_called()

    def test_a_key_with_no_tracker_is_never_written_to(self):
        IssueLink.objects.filter(pk=self.link.pk).update(tracker='')
        self.assertFalse(trackers.write_back(self.stream.id, PR))
        self.assertEqual(self.server.calls, [])
