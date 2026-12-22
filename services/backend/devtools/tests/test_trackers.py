"""Issue keys, phase 3: a connected tracker reads and creates issues for a workstream, and
says the pull request on its issue once. Never a search, never a status change; a tracker
that is down never blocks a workstream.

The per-tracker op mapping is pinned in `integrations/tracker/tests`; this file pins the
plane: what is connected, what creating a workstream does with it, and the write-back.
"""

import time
from datetime import timedelta
from unittest import mock

from django.contrib.auth.models import User
from django.test import TestCase, tag

from agentbuilder.models import Connection
from integrations.tracker import tracker_for
from integrations.tracker._fakes import jira_server

from .. import trackers
from ..factories import mkproject
from ..harness.no_chat import without_chat
from ..models import IssueLink, RunSession

JIRA = tracker_for('jira')
LINEAR = tracker_for('linear')
GITHUB = tracker_for('github_issues')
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
        without_chat(self)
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
        self.assertEqual(
            body['trackers'][0]['ops'], ['get', 'create', 'create_child', 'comment', 'scopes']
        )

    def test_a_tracker_that_is_not_connected_is_refused(self):
        self.connected = []
        r = self.put(issue_tracker='jira', issue_tracker_scope='UF')
        self.assertEqual(r.status_code, 422, r.content)

    def test_a_jira_pick_may_leave_its_project_to_varic(self):
        r = self.put(issue_tracker='jira')
        self.assertEqual(r.status_code, 200, r.content)
        self.assertEqual((r.json()['issue_tracker'], r.json()['issue_tracker_scope']), ('jira', ''))
        self.connected = [JIRA, LINEAR]
        self.assertEqual(self.put(issue_tracker='linear').status_code, 422)

    def test_the_dialog_learns_whether_it_may_offer_create(self):
        url = f'/api/devtools/issue-tracker/?project_id={self.project.id}'
        jira = {'name': 'Jira', 'noun': 'Jira ticket', 'can_create': True, 'scope': 'UF',
                'scope_label': 'UF', 'detected': False}  # fmt: skip
        self.assertEqual(
            self.client.get(url).json(), {'tracker': jira, 'ask': None, 'required': False}
        )
        self.connected = []
        self.assertEqual(
            self.client.get(url).json(), {'tracker': None, 'ask': None, 'required': False}
        )

    def test_an_admins_save_keeps_detected_unless_the_tracker_or_scope_changed(self):
        self.ws.issue_tracker_detected = True
        self.ws.save()
        body = self.put(issue_tracker='jira', issue_tracker_scope='UF', branch_template='{slug}')
        self.assertEqual(
            body.json()['effective'], {'tracker': 'jira', 'scope': 'UF', 'detected': True}
        )
        body = self.put(issue_tracker='jira', issue_tracker_scope='OPS')
        self.assertEqual(
            body.json()['effective'], {'tracker': 'jira', 'scope': 'OPS', 'detected': False}
        )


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

    def test_nothing_connected_means_no_tracker_call(self):
        self.ws.issue_tracker = ''
        self.ws.save()
        self.connected = []
        body = self.create(issue_key='UF-5', create_issue=True)
        self.assertEqual((body['issue']['key'], body['notice']), ('UF-5', ''))
        self.assertEqual(self.server.calls, [])

    def test_one_connected_jira_is_used_with_nothing_chosen(self):
        self.ws.issue_tracker, self.ws.issue_tracker_scope = '', ''
        self.ws.save()
        body = self.create(issue_key='UF-5')
        self.assertEqual(body['issue']['title'], 'Title of UF-5')
        self.assertEqual(IssueLink.objects.get(key='UF-5').tracker, 'jira')


class EffectiveTracker(TrackerCase):
    """R849: the workspace's stored choice while connected; else the one connected MCP
    tracker; else, with several, the latest linked ticket's; never GitHub unless chosen."""

    def setUp(self):
        super().setUp()
        self.ws.issue_tracker, self.ws.issue_tracker_scope = '', ''
        self.ws.save()
        self.url = f'/api/devtools/issue-tracker/?project_id={self.project.id}'

    def effective(self):
        e = trackers.effective(self.project)
        return (e.tracker and e.tracker.id, e.scope, e.detected)

    def linked(self, key, tracker, ago=0):
        stream = RunSession.objects.create(owner=self.user, project=self.project, name=key)
        link = IssueLink.objects.create(session=stream, key=key, tracker=tracker)
        IssueLink.objects.filter(pk=link.pk).update(
            created_at=link.created_at - timedelta(days=ago)
        )

    def test_one_connected_jira_is_used_with_no_settings(self):
        self.assertEqual(self.effective(), ('jira', '', True))
        body = self.create(create_issue=True)
        self.assertEqual((body['issue']['key'], body['notice']), ('UF-77', ''))
        self.assertEqual(dict(self.server.calls)['createJiraIssue']['projectKey'], 'UF')
        self.ws.refresh_from_db()
        self.assertEqual((self.ws.issue_tracker, self.ws.issue_tracker_scope), ('jira', 'UF'))
        self.assertTrue(self.ws.issue_tracker_detected)

    def test_a_stored_choice_still_connected_wins(self):
        self.connected = [JIRA, LINEAR]
        self.linked('UF-1', 'jira')
        self.ws.issue_tracker, self.ws.issue_tracker_scope = 'linear', 'ENG'
        self.ws.save()
        self.assertEqual(self.effective(), ('linear', 'ENG', False))

    def test_a_stored_choice_no_longer_connected_falls_through_to_detection(self):
        self.ws.issue_tracker, self.ws.issue_tracker_scope = 'linear', 'ENG'
        self.ws.save()
        self.assertEqual(self.effective(), ('jira', '', True))

    def test_github_alone_is_never_detected(self):
        self.connected = [GITHUB]
        self.assertEqual(self.effective(), (None, '', False))
        self.assertEqual(self.client.get(self.url).json()['tracker'], None)
        self.assertEqual(self.client.get(self.url).json()['ask'], None)
        self.ws.issue_tracker = 'github_issues'
        self.ws.save()
        self.assertEqual(self.effective(), ('github_issues', 'o/r', False))

    def test_a_connected_mcp_tracker_beats_github(self):
        self.connected = [GITHUB, JIRA]
        self.assertEqual(self.effective()[0], 'jira')

    def test_several_mcp_trackers_follow_the_latest_linked_ticket(self):
        self.connected = [JIRA, LINEAR]
        self.linked('UF-1', 'jira', ago=2)
        self.linked('ENG-1', 'linear', ago=1)
        self.linked('GH-1', 'github_issues')
        self.assertEqual(self.effective(), ('linear', '', True))

    def test_several_with_no_history_detect_none_and_the_dialog_asks(self):
        self.connected = [JIRA, LINEAR]
        self.assertEqual(self.effective(), (None, '', False))
        body = self.client.get(self.url).json()
        self.assertIsNone(body['tracker'])
        asked = body['ask']['trackers']
        self.assertEqual([(t['id'], t['noun']) for t in asked],
                         [('jira', 'Jira ticket'), ('linear', 'Linear issue')])  # fmt: skip
        self.assertEqual([s['value'] for s in asked[0]['scopes']], ['UF'])
        self.assertIsNone(asked[1]['scopes'])

    def test_settings_and_the_dialog_name_the_same_tracker(self):
        self.connected = []
        with mock.patch.object(trackers, 'available',
                               lambda ws, project=None: [JIRA] if project else []):  # fmt: skip
            self.assertEqual(self.effective(), (None, '', False))
            self.assertIsNone(self.client.get(self.url).json()['tracker'])
            naming = self.client.get(f'/api/devtools/workspaces/{self.ws.id}/naming/').json()
        self.assertEqual(naming['effective'], {'tracker': None, 'scope': '', 'detected': False})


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
