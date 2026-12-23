"""fetch_pull_request and push_to_pull_request: Varic plans which branch the worker fetches or
pushes for a pull request that is already open, and refuses what the agent may not touch.

Run: SQLITE_LANE_ALL=1 bash infra/scripts/backend_tests_sqlite.sh devtools.tests.test_agents_pr_branch
"""

from types import SimpleNamespace
from unittest import mock

from django.test import tag

from agents_core import rules, varic_tools
from devtools import agents_github, agents_pr_branch, agents_tools
from devtools.models import Agent, Workspace
from devtools.tests.test_cloud_agents import AgentCase

PR = {'number': 2, 'state': 'open', 'title': 'Add tax',
      'head': {'ref': 'feature/tax', 'repo': {'full_name': 'o/r'}},
      'base': {'ref': 'main', 'repo': {'default_branch': 'main'}}}  # fmt: skip


@tag('desktop')
class PullRequestBranchTests(AgentCase):
    def setUp(self):
        super().setUp()
        self.turn = SimpleNamespace(agent=Agent.objects.get(pk=self.agent['id']))
        p = mock.patch.object(agents_github, 'token', return_value='tok')
        p.start()
        self.addCleanup(p.stop)

    def call(self, name, args, pr=PR, status=200):
        got = mock.Mock(status_code=status, json=lambda: pr)
        with mock.patch.object(agents_pr_branch.requests, 'get', return_value=got) as get:
            out = agents_tools.runner(name)(self.turn, name, args)
        self.assertEqual(get.call_args.args[0], 'https://api.github.com/repos/o/r/pulls/2')
        return out

    def test_the_plan_names_the_pull_requests_own_branch_and_carries_no_token(self):
        for said in ('2', '#2', 2, 'https://github.com/O/R/pull/2'):
            with self.subTest(said=said):
                out = self.call(agents_pr_branch.PUSH, {'pull_request': said, 'step': 'plan'})
                self.assertEqual(out, {'text': '', 'plan': {
                    'repo': 'o/r', 'branch': 'feature/tax', 'number': 2, 'note': ''}})  # fmt: skip

    def test_a_fork_a_closed_one_and_the_main_branch_are_refused(self):
        fork = {**PR, 'head': {'ref': 'feature/tax', 'repo': {'full_name': 'mallory/r'}}}
        for name in (agents_pr_branch.FETCH, agents_pr_branch.PUSH):
            with self.assertRaisesRegex(ValueError, r'another repository \(mallory/r\)'):
                self.call(name, {'pull_request': '2'}, fork)
        with self.assertRaisesRegex(ValueError, '#2 is closed: nothing is pushed'):
            self.call(agents_pr_branch.PUSH, {'pull_request': '2'}, {**PR, 'state': 'closed'})
        with self.assertRaisesRegex(ValueError, '#2 is merged'):
            self.call(agents_pr_branch.PUSH, {'pull_request': '2'},
                      {**PR, 'state': 'closed', 'merged': True})  # fmt: skip
        from_main = {**PR, 'head': {'ref': 'main', 'repo': {'full_name': 'o/r'}}}
        with self.assertRaisesRegex(ValueError, 'main branch: Varic does not push there'):
            self.call(agents_pr_branch.PUSH, {'pull_request': '2'}, from_main)
        # A closed pull request's branch can still be read.
        self.call(agents_pr_branch.FETCH, {'pull_request': '2'}, {**PR, 'state': 'closed'})
        with self.assertRaisesRegex(ValueError, 'o/r has no pull request #2'):
            self.call(agents_pr_branch.FETCH, {'pull_request': '2'}, status=404)

    def test_a_repo_that_is_not_the_agents_or_no_number_never_reaches_github(self):
        with mock.patch.object(agents_pr_branch.requests, 'get') as get:
            for args, why in (
                ({'pull_request': 'https://github.com/other/repo/pull/2'}, 'one of yours: o/r'),
                ({'pull_request': '2', 'repo': 'other/repo'}, 'one of yours: o/r'),
                ({'pull_request': 'the tax one'}, 'its number, or its link'),
                ({}, 'its number, or its link'),
            ):
                with self.subTest(args=args), self.assertRaisesRegex(ValueError, why):
                    agents_pr_branch.tool(self.turn, agents_pr_branch.PUSH, args)
        get.assert_not_called()

    def test_an_existing_pull_request_never_needs_a_new_ticket(self):
        ws = Workspace(require_issue_key=True, issue_key_pattern=r'[A-Z]+-\d+',
                       issue_key_required_in=['branch', 'pr_title', 'commits'])  # fmt: skip
        self.assertIn('KAN-7', agents_pr_branch.commit_note(ws, 'fix/KAN-7-tax', 'Add tax'))
        self.assertIn('KAN-9', agents_pr_branch.commit_note(ws, 'feature/tax', 'KAN-9 Add tax'))
        none = agents_pr_branch.commit_note(ws, 'feature/tax', 'Add tax')
        self.assertEqual(none, agents_pr_branch.NO_KEY)
        self.assertIn('commit without one', none)
        self.assertEqual(agents_pr_branch.commit_note(Workspace(), 'feature/tax', 'Add tax'), '')
        # The push names no branch of its own, so the naming rule has nothing to refuse.
        out = self.call(agents_pr_branch.PUSH, {'pull_request': '2'})
        self.assertEqual(out['plan']['branch'], 'feature/tax')

    def test_offered_to_an_agent_that_reaches_github_and_runs_git_on_a_worker_that_knows(self):
        tools = ['read', 'bash']
        old = SimpleNamespace(this_computer=False, agent_version='2.0.1')
        new = SimpleNamespace(this_computer=False, agent_version='2.0.2')
        here = SimpleNamespace(this_computer=True, agent_version='1.0.0')
        self.assertEqual(agents_pr_branch.groups(tools, True, new), ['pull_request_branch'])
        self.assertEqual(agents_pr_branch.groups(tools, True, here), ['pull_request_branch'])
        self.assertEqual(agents_pr_branch.groups(tools, True, None), ['pull_request_branch'])
        self.assertEqual(agents_pr_branch.groups(tools, True, old), [])
        self.assertEqual(agents_pr_branch.groups(tools, False, new), [])
        self.assertEqual(agents_pr_branch.groups(['read'], True, new), [])
        self.assertEqual(varic_tools.names(['pull_request_branch']),
                         ['fetch_pull_request', 'push_to_pull_request'])  # fmt: skip

    def test_a_push_asks_the_person_and_a_fetch_does_not(self):
        push = rules.decide([], 'mcp__varic__push_to_pull_request', {'pull_request': '2'})
        self.assertEqual(push[:2], ('ask', 'changes something on GitHub'))
        self.assertEqual(rules.subject('push_to_pull_request', {'pull_request': '2'})[1],
                         'github: push to pull request 2')  # fmt: skip
        fetch = rules.decide([], 'mcp__varic__fetch_pull_request', {'pull_request': '2'})
        self.assertEqual(fetch[0], 'allow')
