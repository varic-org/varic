"""Issue keys, phase 5: an agent's "Issues & pull requests" tools, offered only while the
workspace can give them, working with or without a project; the workspace's naming told to an
agent that works on a repo; and the issue-key rule setup read in the repository's files, kept as
a suggestion only.

    infra/scripts/backend_tests.sh devtools.tests.test_agents_issues
"""

from unittest import mock

from django.test import tag

from integrations.tracker import tracker_for
from integrations.tracker._fakes import jira_server

from .. import agents_box, agents_github, agents_issues, execution, issue_key_rule, trackers
from ..factories import mkproject
from ..models import Agent, RunSession, WorkerHost
from .test_agents_system_text import LOGIN
from .test_workspace_agents import Case, _box
from .test_workspace_agents_2 import _turn

JIRA = tracker_for('jira')
NAMED = 'Naming in this workspace'


class _Resp:
    def __init__(self, status, body):
        self.status_code, self._body, self.headers, self.text = status, body, {}, ''

    def json(self):
        return self._body


@tag('desktop')
class IssueToolsCase(Case):
    def setUp(self):
        super().setUp()
        self.ws.default_box = _box(self.ws, 'default')
        self.ws.save(update_fields=['default_box'])
        self.server = jira_server()
        self.connected = []
        for target, fake in (
            ('available', lambda ws, project=None: self.connected),
            ('_credentials', lambda t, project, workspace=None: {}),
            ('_with', lambda t, creds, scope, fn, timeout=None: fn(self.server)),
        ):
            p = mock.patch.object(trackers, target, fake)
            p.start()
            self.addCleanup(p.stop)
        self.token = ''
        p = mock.patch.object(agents_github, 'token', lambda ctx: self.token)
        p.start()
        self.addCleanup(p.stop)

    def agent(self, **body):
        r = self.create(**{'tools': ['read', 'issues'], **body})
        self.assertEqual(r.status_code, 200, r.content)
        return Agent.objects.get(pk=r.json()['id'])

    def spec(self, agent):
        agent.turns.all().delete()
        turn = _turn(Agent.objects.get(pk=agent.pk))
        turn.work.params = {'turn_id': turn.id}
        with LOGIN:
            return agents_box.spec(turn.work)

    def track(self):
        self.connected = [JIRA]
        self.ws.issue_tracker, self.ws.issue_tracker_scope = 'jira', 'UF'
        self.ws.save()


class Offered(IssueToolsCase):
    def test_absent_without_the_capability_never_a_stub(self):
        agent = self.agent(repos=['acme/web'])
        self.assertEqual(agents_issues.capable(agent), {'issues': False, 'pull_requests': False})
        groups = self.spec(agent)['varic_tools']
        self.assertNotIn('issues', groups)
        self.assertNotIn('pull_requests', groups)
        r = self.client.get(f'/api/agents/{agent.id}/issues/')
        self.assertEqual(r.json(), {'issues': False, 'pull_requests': False})

    def test_each_tool_comes_with_its_own_capability(self):
        agent = self.agent(repos=['acme/web'])
        self.token = 'gh'
        self.assertEqual(
            [g for g in self.spec(agent)['varic_tools'] if g in ('issues', 'pull_requests')],
            ['pull_requests'],
        )
        self.track()
        self.assertIn('issues', self.spec(agent)['varic_tools'])
        self.ws.agents_create_issues = False
        self.ws.save()
        self.assertNotIn('issues', self.spec(agent)['varic_tools'])

    def test_only_an_agent_given_the_tool(self):
        self.token = 'gh'
        self.track()
        agent = self.agent(tools=['read'], repos=['acme/web'])
        groups = self.spec(agent)['varic_tools']
        self.assertFalse({'issues', 'pull_requests'} & set(groups))

    def test_the_tool_is_never_handed_to_the_harness(self):
        self.assertNotIn('issues', self.spec(self.agent())['agent']['tools'])


class CreateIssue(IssueToolsCase):
    def test_an_agent_with_no_project_files_in_the_workspace_tracker(self):
        self.track()
        agent = self.agent()
        said = agents_issues.tool(
            _turn(agent), 'create_issue', {'title': 'Login 500s', 'body': 'x'}
        )
        self.assertTrue(said.startswith('Created UF-'), said)
        name, args = next(c for c in self.server.calls if 'create' in c[0])
        self.assertIn('Created by Varic', str(args))

    def test_refused_in_words_when_agents_may_not(self):
        self.track()
        self.ws.agents_create_issues = False
        self.ws.save()
        with self.assertRaisesMessage(ValueError, 'Agents may not create tickets'):
            agents_issues.tool(_turn(self.agent()), 'create_issue', {'title': 'x'})

    def test_a_worker_older_than_the_tools_is_never_offered_them(self):
        self.track()
        agent = self.agent(repos=['acme/web'])
        self.assertTrue(agents_issues.capable(agent)['issues'])
        boxes = WorkerHost.objects.filter(pk=execution.of_agent(agent).box.pk)
        boxes.update(agent_version='1.0.14')
        fresh = Agent.objects.get(pk=agent.pk)
        self.assertEqual(agents_issues.capable(fresh), {'issues': False, 'pull_requests': False})
        boxes.update(agent_version='1.0.15')
        self.assertTrue(agents_issues.capable(Agent.objects.get(pk=agent.pk))['issues'])


class OpenPullRequest(IssueToolsCase):
    def setUp(self):
        super().setUp()
        self.token = 'gh'
        self.ws.branch_template = '{type}/{ticket}-{slug}'
        self.ws.pr_title_template = '{ticket} {title}'
        self.ws.save()

    def plan(self, turn, args, there=()):
        """`there`: branches GitHub already has."""

        def get(url, **kw):
            return _Resp(200 if url.rsplit('/heads/', 1)[-1] in there else 404, {})

        with mock.patch.object(agents_issues.requests, 'get', side_effect=get):
            return agents_issues.tool(turn, 'open_pull_request', {**args, 'step': 'plan'})['plan']

    def test_plan_names_the_branch_the_workspace_way_with_no_project_and_no_token(self):
        turn = _turn(self.agent(repos=['acme/web']))
        plan = self.plan(turn, {'title': 'Fix login', 'issue': 'uf-12'})
        self.assertEqual(plan, {'repo': 'acme/web', 'branch': 'fix/UF-12-fix-login'})

    def test_a_branch_on_github_or_held_by_a_workstream_is_never_reused(self):
        turn = _turn(self.agent(repos=['acme/web']))
        args = {'title': 'Fix login', 'issue': 'UF-12'}
        there = ['fix/UF-12-fix-login']
        self.assertEqual(self.plan(turn, args, there)['branch'], 'fix/UF-12-fix-login-2')
        project = mkproject(name='W', owner=self.user, github_repo='Acme/Web')
        RunSession.objects.create(
            owner=self.user, project=project, name='S', base_branch='fix/uf-12-fix-login-2'
        )
        self.assertEqual(self.plan(turn, args, there)['branch'], 'fix/UF-12-fix-login-3')

    def test_a_key_the_agent_already_wrote_is_not_repeated(self):
        self.track()
        turn = _turn(self.agent(repos=['acme/web']))
        made = _Resp(201, {'html_url': 'https://github.com/acme/web/pull/8'})
        body = 'Fixes the login.\n\nImplements [UF-12](https://acme.atlassian.net/browse/UF-12)'
        args = {'title': 'Fix login', 'issue': 'UF-12', 'step': 'open',
                'branch': 'fix/UF-12-fix-login', 'body': body}  # fmt: skip
        with (
            mock.patch.object(agents_issues.requests, 'get', return_value=_Resp(200, {'default_branch': 'main'})),
            mock.patch.object(agents_issues.requests, 'post', return_value=made) as post,
        ):  # fmt: skip
            agents_issues.tool(turn, 'open_pull_request', args)
        self.assertEqual(post.call_args.kwargs['json']['body'], body)

    def test_open_applies_the_title_body_and_says_it_on_the_issue_once(self):
        self.track()
        turn = _turn(self.agent(repos=['acme/web']))
        made = _Resp(201, {'html_url': 'https://github.com/acme/web/pull/7'})
        args = {
            'title': 'Fix login',
            'issue': 'UF-12',
            'step': 'open',
            'branch': 'fix/UF-12-fix-login-2',
        }
        with (
            mock.patch.object(agents_issues.requests, 'get', return_value=_Resp(200, {'default_branch': 'main'})),
            mock.patch.object(agents_issues.requests, 'post', return_value=made) as post,
        ):  # fmt: skip
            said = agents_issues.tool(turn, 'open_pull_request', args)
            agents_issues.tool(turn, 'open_pull_request', args)
        sent = post.call_args.kwargs['json']
        self.assertEqual(
            (sent['title'], sent['head'], sent['base']), ('UF-12 Fix login', 'fix/UF-12-fix-login-2', 'main')
        )  # fmt: skip
        self.assertIn('Implements UF-12', sent['body'])
        self.assertEqual(
            said, 'Opened https://github.com/acme/web/pull/7 from fix/UF-12-fix-login-2.'
        )
        comments = [n for n, _ in self.server.calls if 'comment' in n.lower()]
        self.assertEqual(len(comments), 1)

    def test_open_refuses_a_branch_it_did_not_name(self):
        turn = _turn(self.agent(repos=['acme/web']))
        args = {'title': 'Fix login', 'issue': 'UF-12', 'step': 'open', 'branch': 'main'}
        with self.assertRaisesMessage(ValueError, 'open_pull_request tool'):
            agents_issues.tool(turn, 'open_pull_request', args)

    def test_a_required_key_is_asked_for_before_anything_is_pushed(self):
        self.ws.require_issue_key, self.ws.issue_key_pattern = True, 'UF-\\d+'
        self.ws.issue_key_required_in = ['branch']
        self.ws.save()
        turn = _turn(self.agent(repos=['acme/web']))
        with self.assertRaisesMessage(ValueError, 'give issue'):
            agents_issues.tool(turn, 'open_pull_request', {'title': 'Fix', 'step': 'plan'})

    def test_with_a_project_its_repo(self):
        project = mkproject(
            name='P', owner=self.user, github_repo='acme/app', execution_mode='cloud'
        )
        plan = self.plan(_turn(self.agent(project_id=project.id)), {'title': 'x'})
        self.assertEqual(plan['repo'], 'acme/app')


class RuleBlock(IssueToolsCase):
    def test_injected_only_when_the_workspace_names_things_and_the_agent_works_on_a_repo(self):
        on_repo = self.agent(name='Repo', repos=['acme/web'])
        self.assertNotIn(NAMED, self.spec(on_repo)['agent']['instructions'])
        self.ws.branch_template, self.ws.commit_template = '{type}/{ticket}-{slug}', '{ticket}:'
        self.ws.save()
        said = self.spec(on_repo)['agent']['instructions']
        self.assertIn('- Branch: {type}/{ticket}-{slug}', said)
        self.assertIn('- Commit messages start with: {ticket}:', said)
        self.assertNotIn(NAMED, self.spec(self.agent(name='Chat'))['agent']['instructions'])


class SetupSuggestion(IssueToolsCase):
    def test_a_found_rule_is_kept_as_a_suggestion_never_applied(self):
        project = mkproject(name='S', owner=self.user)
        project.workspace = self.ws
        found = {'pattern': 'UF-\\d+', 'required_in': ['commits']}
        issue_key_rule.note_found(project, found)
        self.ws.refresh_from_db()
        self.assertEqual(self.ws.issue_key_suggestion, found)
        self.assertFalse(self.ws.require_issue_key)

    def test_a_rule_the_workspace_could_not_save_is_dropped(self):
        project = mkproject(name='S', owner=self.user)
        project.workspace = self.ws
        for bad in ({'pattern': '(a+)+', 'required_in': ['commits']}, {'pattern': 'X', 'required_in': ['nowhere']}, 'x'):  # fmt: skip
            issue_key_rule.note_found(project, bad)
        self.ws.refresh_from_db()
        self.assertEqual(self.ws.issue_key_suggestion, {})

    def test_a_rule_said_mid_setup_is_kept_at_once_and_not_shown_as_a_step(self):
        from .. import setup_inbox

        project = mkproject(name='S', owner=self.user)
        project.workspace = self.ws
        found = {'pattern': 'KAN-\\d+', 'required_in': ['commits']}
        kept = setup_inbox._naming_rule(
            project, [{'event': 'naming_rule', 'found': found}, {'event': 'text'}]
        )
        self.assertEqual(kept, [{'event': 'text'}])
        self.ws.refresh_from_db()
        self.assertEqual(self.ws.issue_key_suggestion, found)
