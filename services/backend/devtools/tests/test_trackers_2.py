"""R849: where a detected Jira's new tickets go is found once — one project, the latest key's
prefix, or the one named like the project or repo — stored on the workspace, and never looked
up again. Ambiguous or unreachable, the dialog asks; nothing ever blocks a workstream.
"""

import time
from unittest import mock

from django.contrib.auth.models import User

from integrations.tracker._fakes import SITE, jira_projects, jira_server

from .. import trackers
from ..models import IssueLink, RunSession, WorkspaceMembership
from .test_trackers import JIRA, LINEAR, TrackerCase

LISTING = 'listJiraProjects'


class ScopeResolution(TrackerCase):
    def setUp(self):
        super().setUp()
        self.ws.issue_tracker, self.ws.issue_tracker_scope = '', ''
        self.ws.save()
        self.url = f'/api/devtools/issue-tracker/?project_id={self.project.id}'

    def listing(self, *keys):
        self.server = jira_server(**{LISTING: (('cloudId',), jira_projects(*keys))})

    def ask(self):
        r = self.client.get(self.url)
        self.assertEqual(r.status_code, 200, r.content)
        return r.json()

    def stored(self):
        self.ws.refresh_from_db()
        return self.ws.issue_tracker, self.ws.issue_tracker_scope, self.ws.issue_tracker_detected

    def fill(self, tracker, scope):
        return self.client.post(self.url, data={'tracker': tracker, 'scope': scope},
                                content_type='application/json')  # fmt: skip

    def test_one_jira_project_is_stored_on_first_open(self):
        body = self.ask()
        self.assertEqual(
            {k: body['tracker'][k] for k in ('name', 'scope', 'scope_label', 'detected')},
            {'name': 'Jira', 'scope': 'UF', 'scope_label': 'UF', 'detected': True},
        )
        self.assertIsNone(body['ask'])
        self.assertEqual(self.stored(), ('jira', 'UF', True))

    def test_several_projects_follow_the_latest_key_prefix(self):
        self.listing('UF', 'OPS')
        stream = RunSession.objects.create(owner=self.user, project=self.project, name='S')
        IssueLink.objects.create(session=stream, key='OPS-3', tracker='jira')
        self.assertEqual(self.ask()['tracker']['scope'], 'OPS')
        self.assertEqual(self.stored(), ('jira', 'OPS', True))

    def test_several_projects_match_the_repo_or_project_name(self):
        self.listing('UF', 'OPS')
        self.project.github_repo = 'acme/uf-web'
        self.project.save()
        self.assertEqual(self.ask()['tracker']['scope'], 'UF')

    def test_no_match_asks_and_stores_nothing(self):
        self.listing('UF', 'OPS')
        body = self.ask()
        self.assertEqual(body['tracker']['scope'], '')
        [asked] = body['ask']['trackers']
        self.assertEqual(asked['id'], 'jira')
        self.assertEqual(
            [(s['value'], s['label'], s['name']) for s in asked['scopes']],
            [('UF', 'UF', 'UF web'), ('OPS', 'OPS', 'OPS web')],
        )
        self.assertEqual(self.stored(), ('', '', False))

    def test_several_sites_store_site_slash_key(self):
        beta = {'cloudId': 'cloud-2', 'url': 'https://beta.atlassian.net', 'name': 'beta'}
        self.server = jira_server(
            getAccessibleAtlassianResources=((), [SITE, beta]),
            **{LISTING: (('cloudId',), lambda a: jira_projects(*(['KAN'] if a['cloudId'] == 'cloud-2' else [])))},
        )  # fmt: skip
        self.assertEqual(self.ask()['tracker']['scope_label'], 'KAN · beta')
        self.assertEqual(self.stored(), ('jira', 'beta/KAN', True))

    def test_a_slow_or_failing_listing_never_blocks_creation(self):
        self.server = jira_server(**{LISTING: (('cloudId',), RuntimeError('down'))})
        body = self.ask()
        self.assertEqual(body['ask']['trackers'][0]['scopes'], None)
        made = self.create(create_issue=True)
        self.assertIsNone(made['issue'])
        self.assertIn('Couldn’t tell', made['notice'])
        self.assertNotIn('createJiraIssue', self.tools())
        self.server = jira_server(**{LISTING: (('cloudId',), lambda a: time.sleep(1))})
        with mock.patch.object(trackers, 'LOOKUP_SECONDS', 0.05):
            started = time.monotonic()
            body = self.ask()
            self.create(create_issue=True)
        self.assertLess(time.monotonic() - started, 0.9)
        self.assertIsNone(body['ask']['trackers'][0]['scopes'])
        self.assertEqual(self.stored(), ('', '', False))

    def test_an_explicit_admin_choice_is_never_overwritten(self):
        self.connected = [JIRA, LINEAR]
        self.ws.issue_tracker, self.ws.issue_tracker_scope = 'linear', 'ENG'
        self.ws.save()
        self.assertEqual(self.ask()['tracker']['scope'], 'ENG')
        self.assertEqual(self.fill('jira', 'UF').status_code, 409)
        self.assertEqual(self.stored(), ('linear', 'ENG', False))
        self.ws.issue_tracker, self.ws.issue_tracker_scope = 'jira', ''
        self.ws.save()
        self.assertEqual(self.ask()['tracker']['scope'], 'UF')
        self.assertEqual(self.stored(), ('jira', 'UF', False))

    def test_an_admin_choice_no_longer_connected_is_replaced_once(self):
        self.connected = [JIRA]
        self.ws.issue_tracker, self.ws.issue_tracker_scope = 'linear', 'ENG'
        self.ws.save()
        self.assertEqual(self.ask()['tracker']['scope'], 'UF')
        self.assertEqual(self.stored(), ('jira', 'UF', True))
        self.ask()
        self.assertEqual(self.tools().count(LISTING), 1)

    def test_a_stale_read_never_overwrites_an_admin_save_in_between(self):
        self.connected = [JIRA]
        self.ws.issue_tracker, self.ws.issue_tracker_scope = 'linear', 'ENG'
        self.ws.save()
        stale = type(self.ws).objects.get(pk=self.ws.pk)
        type(self.ws).objects.filter(pk=self.ws.pk).update(issue_tracker_scope='OPS')
        self.assertFalse(trackers.fill_empty(stale, JIRA, 'UF'))
        self.assertEqual(self.stored(), ('linear', 'OPS', False))

    def test_a_member_fills_an_empty_tracker_once_and_a_second_fill_is_409(self):
        self.connected = [JIRA, LINEAR]
        member = User.objects.create_user('tr_member', 'm@test.com', 'pw')
        WorkspaceMembership.objects.create(
            workspace=self.ws, user=member, role=WorkspaceMembership.Role.MEMBER,
            status=WorkspaceMembership.Status.ACTIVE,
        )  # fmt: skip
        self.client.force_login(member)
        self.assertEqual(self.fill('jira', 'NOPE').status_code, 422)
        self.assertEqual(self.fill('linear', '').status_code, 422)
        r = self.fill('linear', 'ENG')
        self.assertEqual(r.status_code, 200, r.content)
        self.assertEqual(self.stored(), ('linear', 'ENG', True))
        self.assertEqual(self.fill('jira', 'UF').status_code, 409)
        self.assertEqual(self.stored(), ('linear', 'ENG', True))

    def test_a_member_never_makes_github_the_tracker_or_names_its_repo(self):
        # GitHub is in effect only by an admin's pick (R849 §3.1.3); a member's fill would
        # otherwise point agents' tickets at any repository the workspace token reaches.
        from .test_trackers import GITHUB

        self.connected = [GITHUB, JIRA]
        member = User.objects.create_user('tr_gh', 'gh@test.com', 'pw')
        WorkspaceMembership.objects.create(
            workspace=self.ws, user=member, role=WorkspaceMembership.Role.MEMBER,
            status=WorkspaceMembership.Status.ACTIVE,
        )  # fmt: skip
        self.client.force_login(member)
        self.assertEqual(self.fill('github_issues', 'someone/else').status_code, 422)
        self.assertEqual(self.stored(), ('', '', False))

    def test_an_outsider_cannot_fill(self):
        outsider = User.objects.create_user('tr_out', 'out@test.com', 'pw')
        self.client.force_login(outsider)
        self.assertEqual(self.fill('jira', 'UF').status_code, 404)
        self.assertEqual(self.stored(), ('', '', False))

    def test_resolved_once_no_listing_call_on_the_next_open(self):
        self.ask()
        self.ask()
        self.create(create_issue=True)
        self.assertEqual(self.tools().count(LISTING), 1)
