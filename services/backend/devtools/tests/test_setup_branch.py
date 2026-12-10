"""Before the first setup run: "Is `<branch>` your main branch?", asked once (owner, 2026-12-09).

The branch is learned first (GitHub's default -- here `develop`, neither main nor master) and
shown for a yes, or another branch by name checked against the repository's list. A default
nobody could learn gets no prefilled Yes. Confirmed, it is never asked again -- unless the
branch is gone from the remote.

These use the no-box path: a run that starts answers 202 `queued` (R425).

Run: infra/scripts/backend_tests.sh devtools.tests.test_setup_branch
"""

from unittest import mock

from django.contrib.auth.models import User
from django.test import Client, TestCase

from .. import repo_branches, setup_inbox
from ..factories import builtin_harness, give_anthropic
from ..models import HostWork, Project, Workspace, WorkspaceMembership
from .test_setup_cloud import _cage_on, _github_ok

BRANCHES = ['develop', 'feature/x', 'main']


def _remote(default='develop', names=BRANCHES, reached=True):
    fetched = repo_branches.BranchFetch(list(names), True, None if reached else 'unreachable')
    return (
        mock.patch.object(repo_branches, 'default_of', return_value=default),
        mock.patch.object(repo_branches, 'fetch', return_value=fetched),
    )


class SetupBranchTest(TestCase):
    def setUp(self):
        self.user = User.objects.create_user('owner', 'owner@example.com', 'pw')
        self.workspace = Workspace.objects.create(name='w', slug='w', created_by=self.user)
        WorkspaceMembership.objects.create(
            workspace=self.workspace, user=self.user, status=WorkspaceMembership.Status.ACTIVE
        )
        self.project = Project.objects.create(
            harness=builtin_harness('claude'),
            name='acme',
            owner=self.user,
            workspace=self.workspace,
            github_repo='acme/acme',
        )
        give_anthropic(self.project)
        self.client = Client()
        self.client.force_login(self.user)

    def _post(self, body, **remote):
        a, b = _remote(**remote)
        with _cage_on(), _github_ok(), a, b:
            return self.client.post(
                f'/api/devtools/setup/capture/?project_id={self.project.id}',
                data=body,
                content_type='application/json',
            )

    def _ask(self, body=None, **remote):
        r = self._post(body or {}, **remote)
        self.assertEqual(r.status_code, 202, r.content)
        asks = r.json().get('asks')
        self.assertTrue(asks, r.json())
        return asks[0]

    def _pending(self):
        from setup_core import transcript as tx

        return tx.pending(setup_inbox.transcript(setup_inbox._row(self.project)))

    def test_asked_before_the_first_run_with_githubs_default(self):
        ask = self._ask()
        self.assertIn('Is `develop` your main branch?', ask['question'])
        self.assertEqual(ask['options'][0], 'Yes, use `develop`')
        self.assertEqual(ask['recommended'], 'Yes, use `develop`')
        self.assertIn('feature/x', ask['options'])
        self.assertFalse(HostWork.objects.filter(project=self.project).exists())
        self.assertEqual([a['id'] for a in self._pending()], [ask['id']])

    def test_asked_once_a_second_press_shows_the_same_question(self):
        first = self._ask()
        second = self._ask()
        self.assertEqual(first['id'], second['id'])

    def test_yes_stores_confirms_and_starts_the_run(self):
        ask = self._ask({'say': 'run the api only'})
        r = self._post({'answer': {'id': ask['id'], 'value': 'Yes, use `develop`'}})
        self.assertEqual(r.status_code, 202, r.content)
        self.assertEqual(r.json()['state'], 'queued')
        self.project.refresh_from_db()
        self.assertEqual(
            (self.project.default_branch, self.project.branch_from), ('develop', 'github')
        )
        self.assertIsNotNone(self.project.branch_confirmed_at)
        work = HostWork.objects.get(project=self.project)
        # The message that met the question is the run's first.
        self.assertIn('run the api only', work.params.get('note', ''))
        self.assertEqual(self._pending(), [])

    def test_a_typed_branch_on_the_list_is_stored(self):
        ask = self._ask()
        r = self._post({'answer': {'id': ask['id'], 'value': 'Use another branch: `feature/x`'}})
        self.assertEqual(r.json()['state'], 'queued')
        self.project.refresh_from_db()
        self.assertEqual(
            (self.project.default_branch, self.project.branch_from), ('feature/x', 'user')
        )

    def test_an_unknown_branch_is_asked_again_with_the_list(self):
        ask = self._ask()
        r = self._post({'answer': {'id': ask['id'], 'value': 'nope'}})
        again = r.json()['asks'][0]
        self.assertNotEqual(again['id'], ask['id'])
        self.assertIn('`nope` is not a branch of acme/acme.', again['question'])
        self.assertIn('feature/x', again['options'])
        self.project.refresh_from_db()
        self.assertIsNone(self.project.branch_confirmed_at)
        self.assertFalse(HostWork.objects.filter(project=self.project).exists())

    def test_a_skip_is_asked_again_and_never_stored_as_a_branch(self):
        skipped = 'Skipped — I haven’t decided. Don’t do it, or take the safe path and tell me what you chose.'
        for value in (skipped, 'no', ''):
            with self.subTest(value=value):
                ask = self._ask()
                again = self._post({'answer': {'id': ask['id'], 'value': value}}).json()['asks'][0]
                self.assertTrue(
                    again['question'].startswith('Setup starts once a branch is chosen.')
                )
                self.assertNotIn('Skipped', again['question'])
        self.project.refresh_from_db()
        self.assertIsNone(self.project.branch_confirmed_at)
        self.assertNotIn('Skipped', self.project.default_branch)
        self.assertFalse(HostWork.objects.filter(project=self.project).exists())

    def test_a_name_git_would_refuse_is_never_stored(self):
        for bad in ('has space', 'a..b', 'x.lock', '.hidden', 'a//b', '-x', '@', 'end/'):
            with self.subTest(bad=bad):
                ask = self._ask(default=None, names=[], reached=False)
                r = self._post({'answer': {'id': ask['id'], 'value': bad}}, names=[], reached=False)
                self.assertIn('That names no branch.', r.json()['asks'][0]['question'])
        self.assertIsNone(Project.objects.get(pk=self.project.pk).branch_confirmed_at)

    def test_an_unknown_default_has_no_prefilled_yes(self):
        ask = self._ask(default=None)
        self.assertIn('could not learn the default branch', ask['question'])
        self.assertEqual(ask['recommended'], '')
        self.assertFalse(any(o.startswith('Yes') for o in ask['options']))
        self.assertEqual(ask['options'], BRANCHES)

    def test_no_list_accepts_a_plausible_name(self):
        ask = self._ask(default=None, names=[], reached=False)
        r = self._post({'answer': {'id': ask['id'], 'value': 'trunk'}}, names=[], reached=False)
        self.assertEqual(r.json()['state'], 'queued')
        self.project.refresh_from_db()
        self.assertEqual(self.project.default_branch, 'trunk')

    def test_not_asked_again_after_confirmation(self):
        ask = self._ask()
        self._post({'answer': {'id': ask['id'], 'value': 'Yes, use `develop`'}})
        HostWork.objects.filter(project=self.project).delete()
        r = self._post({})
        self.assertEqual(r.json().get('state'), 'queued')
        self.assertNotIn('asks', r.json())

    def test_a_branch_gone_from_the_remote_is_asked_again(self):
        ask = self._ask()
        self._post({'answer': {'id': ask['id'], 'value': 'Use another branch: feature/x'}})
        HostWork.objects.filter(project=self.project).delete()
        again = self._ask(names=['develop', 'main'])
        self.assertIn('`feature/x` is not on the remote any more.', again['question'])
        self.project.refresh_from_db()
        self.assertIsNone(self.project.branch_confirmed_at)

    def test_status_shows_the_question_pending(self):
        ask = self._ask()
        with _cage_on():
            out = self.client.get(
                f'/api/devtools/setup/status/?project_id={self.project.id}'
            ).json()
        self.assertEqual([q['id'] for q in out['pending_asks']], [ask['id']])
