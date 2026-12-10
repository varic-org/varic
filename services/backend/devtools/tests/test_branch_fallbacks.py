"""No reader of a project's branch falls back to a silent `main` (R744).

`Project.default_branch` holds 'main' as a placeholder until the branch is learned
(`branch_from` ''). Every place that hands the branch on -- the agent turn, the box's
assignments, a rulebook scan, the runner's credentials, the project row, the branch picker,
the ticket path check, the rulebook drift -- reads `branch_truth`: the learned branch, GitHub's
default learned on the spot, or '' (the box or runner takes the remote's own HEAD).

Run: infra/scripts/backend_tests.sh devtools.tests.test_branch_fallbacks
"""

from unittest import mock

from django.contrib.auth.models import User
from django.test import TestCase

from .. import agents_box, branch_truth, repo_branches
from ..api import core_projects, core_rulebook, tickets
from ..factories import give_anthropic, give_github, mkproject
from ..models import RunnerToken
from .test_branch_truth import _github, _token


class _Unlearned(TestCase):
    def setUp(self):
        self.user = User.objects.create_user('o', 'o@example.com', 'pw')
        self.project = mkproject(
            owner=self.user,
            name='p',
            github_repo='acme/app',
            branch_from='',
            branch_confirmed_at=None,
        )
        self.assertEqual(self.project.default_branch, 'main')  # the placeholder


class OfTest(_Unlearned):
    def test_learns_githubs_default_once(self):
        with _token(), _github('develop'):
            self.assertEqual(branch_truth.of(self.project), 'develop')
        with _token(), _github(None):
            self.assertEqual(branch_truth.of(self.project), 'develop')  # stored

    def test_github_silent_is_empty_never_the_placeholder(self):
        with _token(), _github(None):
            self.assertEqual(branch_truth.of(self.project), '')


class ReadersTest(_Unlearned):
    def test_an_agent_turn_gets_the_learned_branch_or_none(self):
        with _token(), _github(None):
            self.assertEqual(agents_box._repo(self.project)['default_branch'], '')
        with _token(), _github('trunk'):
            self.assertEqual(agents_box._repo(self.project)['default_branch'], 'trunk')

    def test_the_project_row_says_unknown_not_main(self):
        self.assertEqual(core_projects._project_out(self.project, self.user).default_branch, '')
        branch_truth.choose(self.project, 'develop')
        self.assertEqual(
            core_projects._project_out(self.project, self.user).default_branch, 'develop'
        )

    def test_the_branch_picker_puts_no_invented_main_first(self):
        self.client.force_login(self.user)
        got = repo_branches.BranchFetch(['feature', 'trunk'], True, None)
        with (
            _token(),
            _github(None),
            mock.patch.object(repo_branches, 'fetch', return_value=got),
        ):
            r = self.client.get(f'/api/devtools/branches/?project_id={self.project.id}')
        self.assertEqual(r.status_code, 200, r.content)
        self.assertEqual(r.json(), {'default_branch': '', 'branches': ['feature', 'trunk']})

    def asked_only_for_the_repo(self, get):
        urls = [c.args[0] for c in get.call_args_list]
        self.assertEqual(urls, ['https://api.github.com/repos/acme/app'])

    def test_the_ticket_path_check_never_reads_a_guessed_main(self):
        with (
            _token(),
            _github(None) as get,
            mock.patch.object(tickets, 'github_token_for', return_value='ghp_x'),
        ):
            self.assertIsNone(tickets._repo_file_set(self.project))
        self.asked_only_for_the_repo(get)

    def test_the_rulebook_drift_is_unknown_when_the_branch_is(self):
        rb = mock.Mock(last_scan_commit='abc1234')
        with (
            _token(),
            _github(None) as get,
            mock.patch.object(core_rulebook, 'github_token_for', return_value='ghp_x'),
        ):
            self.assertIsNone(core_rulebook._commits_behind(self.project, rb))
        self.asked_only_for_the_repo(get)

    def test_the_runner_is_sent_the_learned_branch_or_empty(self):
        give_github(self.project)
        give_anthropic(self.project)
        token = RunnerToken.objects.create(project=self.project)

        def creds():
            return self.client.get(
                '/api/devtools/runner/credentials/', HTTP_AUTHORIZATION=f'Bearer {token.token}'
            )

        with _github(None):
            r = creds()
        self.assertEqual(r.status_code, 200, r.content)
        self.assertEqual(r.json()['default_branch'], '')
        with _github('trunk'):
            self.assertEqual(creds().json()['default_branch'], 'trunk')
