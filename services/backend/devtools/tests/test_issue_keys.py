"""Issue keys, phase 1: a workstream carries at most one implementing issue key, typed by a
person; `{ticket}` puts it in the branch and pull request title in place of the unique id; the
pull request body says it implements it; naming is set once per workspace.

The renderer rules are pinned in `runner/tests/test_branch_naming_twins.py`; this file pins
the product behaviour through the API a person and a runner actually use.
"""

from django.contrib.auth.models import User
from django.db import IntegrityError, transaction
from django.test import TestCase, tag

from ..factories import mkproject
from ..harness.no_chat import without_chat
from ..models import DevToolsTicket, IssueLink, RunnerToken, RunSession

TEMPLATE = '{type}/{ticket}-{slug}'


@tag('desktop')
class IssueKeyTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user('ik_user', 'ik@test.com', 'pw')
        self.project = mkproject(name='X', github_repo='o/r', owner=self.user)
        self.ws = self.project.workspace
        self.client.force_login(self.user)
        without_chat(self)

    def _naming(self, **fields):
        return self.client.put(
            f'/api/devtools/workspaces/{self.ws.id}/naming/', data=fields,
            content_type='application/json',
        )  # fmt: skip

    def _create(self, name, **extra):
        return self.client.post(
            f'/api/devtools/streams/?project_id={self.project.id}',
            data={'name': name, **extra},
            content_type='application/json',
        )

    def _issue(self, stream_id, method='put', key='UF-1394', project=None):
        pid = (project or self.project).id
        url = f'/api/devtools/streams/{stream_id}/issue/?project_id={pid}'
        if method == 'delete':
            return self.client.delete(url)
        return self.client.put(url, data={'issue_key': key}, content_type='application/json')

    # ── creation ──────────────────────────────────────────────────────────────
    def test_a_key_given_at_creation_is_the_branch_in_place_of_the_id(self):
        self._naming(branch_template=TEMPLATE)
        body = self._create('Login fix', issue_key='UF-1394').json()
        self.assertEqual(body['base_branch'], 'fix/UF-1394-login-fix')
        self.assertEqual(body['issue']['key'], 'UF-1394')
        self.assertTrue(body['issue']['in_branch'])

    def test_a_second_workstream_on_the_same_key_gets_a_suffix(self):
        self._naming(branch_template='{type}/{ticket}')
        self.assertEqual(self._create('A', issue_key='UF-1').json()['base_branch'], 'feat/UF-1')
        self.assertEqual(self._create('B', issue_key='UF-1').json()['base_branch'], 'feat/UF-1-2')

    def test_no_key_collapses_issue_and_keeps_the_id(self):
        self._naming(branch_template=TEMPLATE)
        body = self._create('Login feature').json()
        self.assertEqual(body['base_branch'], f'feat/login-feature-s{body["id"]}')
        self.assertIsNone(body['issue'])

    def test_a_template_without_issue_ignores_the_key_in_the_branch(self):
        body = self._create('Login feature', issue_key='UF-7').json()
        self.assertEqual(body['base_branch'], f'runner/feat/login-feature-s{body["id"]}')
        self.assertEqual(body['issue']['key'], 'UF-7')

    def test_a_malformed_key_is_refused_under_its_field_and_creates_nothing(self):
        for bad in ('1394', 'UF 1394', 'UF-', 'UF-1394; rm', 'A' * 40 + '-1'):
            with self.subTest(key=bad):
                r = self._create('Login fix', issue_key=bad)
                self.assertEqual(r.status_code, 422, r.content)
                self.assertEqual(r.json()['field'], 'issue_key')
        self.assertFalse(RunSession.objects.filter(project=self.project).exists())

    def test_the_dialog_preview_matches_the_minted_branch(self):
        self._naming(branch_template=TEMPLATE)
        r = self.client.post(
            f'/api/devtools/branch-preview/?project_id={self.project.id}',
            data={'name': 'Login fix', 'issue_key': 'UF-1394'},
            content_type='application/json',
        )
        self.assertEqual(r.json()['branch'], 'fix/UF-1394-login-fix')

    def test_a_key_is_upper_case_and_collides_whatever_its_case(self):
        self._naming(branch_template='{type}/{ticket}')
        body = self._create('A', issue_key='uf-1').json()
        self.assertEqual((body['base_branch'], body['issue']['key']), ('feat/UF-1', 'UF-1'))
        RunSession.objects.filter(pk=body['id']).update(base_branch='feat/uf-1')
        self.assertEqual(self._create('B', issue_key='UF-1').json()['base_branch'], 'feat/UF-1-2')

    def test_a_branch_held_in_another_project_on_the_same_repo_is_taken(self):
        self._naming(branch_template='{type}/{ticket}')
        twin = mkproject(name='Twin', github_repo='O/R', owner=self.user, workspace=self.ws)
        RunSession.objects.create(owner=self.user, project=twin, name='T', base_branch='feat/UF-1')
        self.assertEqual(self._create('A', issue_key='UF-1').json()['base_branch'], 'feat/UF-1-2')

    def test_a_mint_that_loses_the_race_mints_again(self):
        from .. import branch_claim

        self._naming(branch_template='{type}/{ticket}')
        first = RunSession.objects.create(owner=self.user, project=self.project, name='A')
        second = RunSession.objects.create(owner=self.user, project=self.project, name='B')
        first.base_branch = 'feat/UF-1'
        first.save()
        names = iter(['feat/UF-1', 'feat/UF-1-2'])
        branch_claim.store(second, lambda: next(names))
        second.refresh_from_db()
        self.assertEqual(second.base_branch, 'feat/UF-1-2')

    def test_issue_only_naming_with_no_key_falls_back_to_the_default_name(self):
        self._naming(branch_template='{ticket}')
        body = self._create('Login fix').json()
        self.assertEqual(body['base_branch'], f'runner/fix/login-fix-s{body["id"]}')

    def test_the_dialog_preview_marks_the_id_it_cannot_know_and_never_counts(self):
        self._naming(branch_template='{type}/{slug}-{id}')
        r = self.client.post(
            f'/api/devtools/branch-preview/?project_id={self.project.id}',
            data={'name': 'Login fix'}, content_type='application/json',
        )  # fmt: skip
        self.assertEqual(r.json()['branch'], 'fix/login-fix-s<id>')
        made = self._create('Login fix').json()['base_branch']
        self.assertEqual(made, f'fix/login-fix-s{RunSession.objects.get().id}')

    def test_the_preview_places_a_ticket_to_be_created_where_its_key_goes(self):
        def preview(**data):
            r = self.client.post(
                f'/api/devtools/branch-preview/?project_id={self.project.id}',
                data={'name': 'Login', **data}, content_type='application/json',
            )  # fmt: skip
            self.assertEqual(r.status_code, 200, r.content)
            return r.json()['branch']

        self._naming(branch_template='{type}/{ticket}-{slug}')
        self.assertEqual(preview(create_issue=True), 'feat/<ticket_id>-login')
        self.assertEqual(preview(create_issue=True, issue_key='uf-7'), 'feat/UF-7-login')
        self.assertEqual(preview(), 'feat/login-s<id>')
        self._naming(branch_template='{type}/{slug}')
        self.assertEqual(preview(create_issue=True), 'feat/login-s<id>')
        made = self._create('Login').json()['base_branch']
        self.assertNotRegex(made, '[<>]')

    def test_in_branch_is_the_key_itself_not_a_longer_one(self):
        from ..issue_keys import in_branch

        self.assertTrue(in_branch('UF-1', 'feat/uf-1-login'))
        self.assertTrue(in_branch('UF-1', 'UF-1'))
        self.assertFalse(in_branch('UF-1', 'feat/UF-12-login'))
        self.assertFalse(in_branch('UF-1', 'feat/XUF-1-login'))

    # ── linked later ──────────────────────────────────────────────────────────
    def test_a_key_linked_later_leaves_the_branch_and_reaches_the_pr_title(self):
        # No PR-title or commit template: the defaults carry the key, `{type}: {title} ({ticket})`
        # and `{ticket}:`.
        self._naming(branch_template=TEMPLATE)
        stream = self._create('Login fix').json()
        out = self._issue(stream['id']).json()
        self.assertEqual(out['base_branch'], stream['base_branch'])
        self.assertFalse(out['issue']['in_branch'])
        DevToolsTicket.objects.create(
            id='LF-001', agent='a', type='feature', status='queued', prerequisites=[],
            what_to_do='Fix login', acceptance_criteria=[], notes='', owner=self.user,
            project=self.project, stream_id=stream['id'],
        )  # fmt: skip
        token = RunnerToken.objects.create(project=self.project).token
        claim = self.client.get(
            '/api/devtools/runner/next-job-v2/', HTTP_AUTHORIZATION=f'Bearer {token}'
        ).json()
        self.assertEqual(claim['pr_title'], 'fix: Fix login (UF-1394)')
        self.assertEqual(claim['commit_prefix'], {'LF-001': 'UF-1394:'})
        self.assertEqual(
            claim['issue_lines'], [{'key': 'UF-1394', 'url': '', 'role': 'implements'}]
        )

    def _get(self, stream_id):
        r = self.client.get(f'/api/devtools/streams/?project_id={self.project.id}')
        return next(s for s in r.json() if s['id'] == stream_id)

    def test_linking_again_replaces_and_unlinking_removes_every_trace(self):
        stream = self._create('Login fix', issue_key='UF-1').json()
        self.assertEqual(self._issue(stream['id'], key='UF-2').json()['issue']['key'], 'UF-2')
        self.assertEqual(IssueLink.objects.filter(session_id=stream['id']).count(), 1)
        self.assertIsNone(self._issue(stream['id'], method='delete').json()['issue'])
        self.assertFalse(IssueLink.objects.filter(session_id=stream['id']).exists())

    def test_another_workspaces_workstream_is_not_found(self):
        stream = self._create('Login fix').json()
        stranger = User.objects.create_user('ik_other', 'o@test.com', 'pw')
        theirs = mkproject(name='Y', github_repo='o/y', owner=stranger)
        self.client.force_login(stranger)
        self.assertEqual(self._issue(stream['id'], project=theirs).status_code, 404)
        self.assertEqual(self._issue(stream['id']).status_code, 404)
        self.assertEqual(self._issue(stream['id'], method='delete').status_code, 404)

    # ── the model ─────────────────────────────────────────────────────────────
    def test_a_workstream_has_at_most_one_implementing_issue(self):
        session = RunSession.objects.create(owner=self.user, project=self.project, name='S')
        IssueLink.objects.create(session=session, key='UF-1')
        IssueLink.objects.create(session=session, key='UF-2', role=IssueLink.Role.RELATES)
        with self.assertRaises(IntegrityError), transaction.atomic():
            IssueLink.objects.create(session=session, key='UF-3')

    # ── naming is the workspace's ─────────────────────────────────────────────
    def test_only_a_workspace_admin_sets_naming_and_projects_inherit_it(self):
        member = User.objects.create_user('ik_member', 'm@test.com', 'pw')
        from ..models import WorkspaceMembership

        WorkspaceMembership.objects.create(
            workspace=self.ws, user=member, role=WorkspaceMembership.Role.MEMBER,
            status=WorkspaceMembership.Status.ACTIVE,
        )  # fmt: skip
        self.assertEqual(self._naming(branch_template=TEMPLATE).status_code, 200)
        self.client.force_login(member)
        self.assertEqual(self._naming(branch_template='x/{slug}').status_code, 403)
        got = self.client.get(f'/api/devtools/workspaces/{self.ws.id}/naming/').json()
        self.assertEqual(got['branch_template'], TEMPLATE)
        other = mkproject(name='Z', github_repo='o/z', owner=self.user, workspace=self.ws)
        out = self.client.get(f'/api/devtools/projects/{other.id}/').json()
        self.assertEqual(out['branch_template'], TEMPLATE)
        # A project PATCH carrying a template changes nothing: there is no per-project naming.
        self.client.force_login(self.user)
        self.client.patch(
            f'/api/devtools/projects/{other.id}/', data={'branch_template': 'x/{slug}'},
            content_type='application/json',
        )  # fmt: skip
        self.ws.refresh_from_db()
        self.assertEqual(self.ws.branch_template, TEMPLATE)

    def test_the_preview_shows_names_with_and_without_an_issue(self):
        r = self.client.post(
            f'/api/devtools/workspaces/{self.ws.id}/naming/preview/',
            data={'branch_template': TEMPLATE, 'pr_title_template': '{ticket}: {title}'},
            content_type='application/json',
        ).json()
        self.assertEqual(r['branch']['rendered_with_issue'], 'feat/PROJ-123-checkout-redesign')
        self.assertEqual(r['branch']['rendered'], 'feat/checkout-redesign-s58')
        self.assertEqual(r['pr_title']['rendered_with_issue'], 'PROJ-123: Checkout redesign')
        self.assertEqual(r['pr_title']['rendered'], 'Checkout redesign')
        plain = self.client.post(
            f'/api/devtools/workspaces/{self.ws.id}/naming/preview/', data={},
            content_type='application/json',
        ).json()  # fmt: skip
        self.assertIsNone(plain['branch']['rendered_with_issue'])
