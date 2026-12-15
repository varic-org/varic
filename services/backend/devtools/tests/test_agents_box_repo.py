from types import SimpleNamespace
from unittest import TestCase, mock

from devtools import agents_box


class BoxRepoTests(TestCase):
    def setUp(self):
        self.project = SimpleNamespace(id=4, github_repo='o/project')
        for target, value in (
            ('devtools.agents_box.branch_truth.of', 'trunk'),
            ('devtools.agents_box.agents_github.token', 'ghs_ctx'),
            ('devtools.credresolve.github_token_for', 'ghs_project'),
            # the person's own GitHub, so `team_meant_for` passes on any machine (CI is the server)
            ('devtools.agents_github.local_box.on_this_computer', True),
        ):
            mock.patch(target, return_value=value).start()
        self.addCleanup(mock.patch.stopall)

    def repo(self, repos, project='default'):
        project = self.project if project == 'default' else project
        return agents_box._repo(project, SimpleNamespace(repos=repos), object())

    def test_the_agents_own_repo_is_cloned_even_when_it_is_not_the_projects(self):
        got = self.repo(['o/picked', 'o/second'])
        self.assertEqual((got['github_repo'], got['github_token']), ('o/picked', 'ghs_ctx'))
        self.assertEqual(got['default_branch'], '')

    def test_every_repo_of_the_agent_is_sent_first_one_first(self):
        self.assertEqual(self.repo(['o/a', 'o/b', 'o/c'])['github_repos'], ['o/a', 'o/b', 'o/c'])

    def test_an_agent_with_no_project_can_still_be_given_repos(self):
        got = self.repo(['o/a', 'o/b'], project=None)
        self.assertEqual((got['project_id'], got['github_repo'], got['github_repos']),
                         (None, 'o/a', ['o/a', 'o/b']))  # fmt: skip

    def test_only_the_repos_the_team_token_may_reach_are_sent(self):
        with mock.patch('devtools.agents_box.agents_github.team_meant_for',
                        side_effect=lambda agent, names: names[0] != 'o/elsewhere'):  # fmt: skip
            got = self.repo(['o/elsewhere', 'o/mine', 'o/also'])
        self.assertEqual(
            (got['github_repo'], got['github_repos']), ('o/mine', ['o/mine', 'o/also'])
        )

    def test_the_projects_own_repo_keeps_its_branch(self):
        got = self.repo(['O/Project'])
        self.assertEqual((got['github_repo'], got['default_branch']), ('O/Project', 'trunk'))

    def test_an_agent_with_no_repo_of_its_own_gets_the_projects(self):
        got = self.repo([])
        self.assertEqual((got['github_repo'], got['github_token']), ('o/project', 'ghs_project'))

    def test_no_project_and_no_repo_is_a_scratch_folder(self):
        got = self.repo([], project=None)
        self.assertEqual(
            (got['project_id'], got['github_repo'], got['github_token']), (None, '', '')
        )

    def test_a_repo_the_team_token_must_not_reach_is_not_cloned(self):
        with mock.patch('devtools.agents_box.agents_github.team_meant_for', return_value=False):
            got = self.repo(['o/elsewhere'])
        self.assertEqual((got['github_repo'], got['github_token']), ('', ''))
