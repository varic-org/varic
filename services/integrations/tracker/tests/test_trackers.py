"""Issue trackers: one file each, five operations at most, mapped onto each vendor's real
tools, and nothing anywhere that searches a tracker or changes an issue's status.

    cd services && python -m unittest integrations.tracker.tests.test_trackers -v
"""

import ast
import json
import os
import unittest
from pathlib import Path

from integrations.mcp import preset_ids
from integrations.tracker import OPS, Tracker, TrackerError, tracker_for, tracker_ids, trackers
from integrations.tracker._fakes import (
    SITE,
    FakeGithub,
    jira_projects,
    jira_server,
    jira_types,
    linear_server,
)
from integrations.tracker.base import CREATED_BY, Issue

_SERVICES = Path(__file__).resolve().parents[3]
_FOLDER = Path(__file__).resolve().parents[1]


class RegistryContract(unittest.TestCase):
    def test_every_tracker_is_a_file_and_offers_only_the_five_operations(self):
        self.assertEqual(tracker_ids(), ['github_issues', 'jira', 'linear'])
        self.assertEqual(OPS, ('get', 'create', 'create_child', 'comment', 'scopes'))
        for t in trackers().values():
            self.assertIsInstance(t, Tracker)
            self.assertTrue(set(t.ops()) <= set(OPS))
            self.assertIn('get', t.ops())
            self.assertTrue(t.noun, t.id)

    def test_an_mcp_tracker_rides_a_preset_that_exists(self):
        for t in trackers().values():
            if t.preset:
                self.assertIn(t.preset, preset_ids(), t.id)

    def test_nothing_searches_a_tracker_or_changes_a_status(self):
        named = set()
        for path in _FOLDER.glob('*.py'):
            for node in ast.walk(ast.parse(path.read_text())):
                if isinstance(node, ast.Constant) and isinstance(node.value, str):
                    named.add(node.value)
        for word in ('search', 'transition', 'Jql', 'list_issues', 'update_issue', 'state'):
            self.assertFalse([n for n in named if word.lower() in n.lower() and ' ' not in n], word)

    def test_no_code_outside_this_folder_compares_a_tracker_id(self):
        ids = set(tracker_ids())
        offenders = []
        for path in sorted(_SERVICES.rglob('*.py')):
            rel = path.relative_to(_SERVICES)
            if _FOLDER in path.parents or 'tests' in rel.parts or 'migrations' in rel.parts:
                continue
            if 'node_modules' in rel.parts or path.name.startswith('test_'):
                continue
            try:
                tree = ast.parse(path.read_text(encoding='utf-8'))
            except (SyntaxError, UnicodeDecodeError):
                continue
            for node in ast.walk(tree):
                if isinstance(node, (ast.Compare, ast.MatchValue, ast.Dict, ast.Set, ast.Tuple)):
                    for c in ast.walk(node):
                        if isinstance(c, ast.Constant) and c.value in ids:
                            offenders.append(f'{rel}:{node.lineno} names {c.value!r}')
        self.assertEqual(offenders, [], 'ask the Tracker, never its id:\n' + '\n'.join(offenders))


class JiraOps(unittest.TestCase):
    jira = tracker_for('jira')

    def test_get_reads_the_issue_on_the_first_site(self):
        link = jira_server()
        issue = self.jira.get(link, 'UF-12')
        self.assertEqual((issue.key, issue.title, issue.url),
                         ('UF-12', 'Title of UF-12', 'https://acme.atlassian.net/browse/UF-12'))  # fmt: skip
        self.assertEqual(
            link.calls[-1], ('getJiraIssue', {'cloudId': 'cloud-1', 'issueIdOrKey': 'UF-12'})
        )

    def test_an_epic_and_a_story_take_children_a_task_does_not(self):
        for kind, child in (('Epic', 'Task'), ('Story', 'Subtask'), ('Task', '')):
            link = jira_server(
                getJiraIssue=(
                    ('cloudId', 'issueIdOrKey'),
                    {'key': 'UF-1', 'fields': {'summary': 's', 'issuetype': {'name': kind}}},
                )
            )
            issue = self.jira.get(link, 'UF-1')
            self.assertEqual((issue.takes_children, issue.child_kind), (bool(child), child), kind)

    def test_create_and_create_child_send_the_project_type_and_footer(self):
        link = jira_server()
        made = self.jira.create(link, 'UF', '', 'Login fix', 'Why')
        tool, args = link.calls[-1]
        self.assertEqual((tool, made.key), ('createJiraIssue', 'UF-77'))
        self.assertEqual(
            (args['projectKey'], args['issueType'], args['summary']),
            ('UF', 'Task', 'Login fix'),
        )
        self.assertTrue(args['description'].endswith(CREATED_BY))
        self.jira.create_child(
            link,
            Issue('UF-5', kind='Story', takes_children=True, child_kind='Subtask'),
            'Do it',
            '',
        )
        args = link.calls[-1][1]
        self.assertEqual(
            (args['parent'], args['issueType'], args['projectKey']), ('UF-5', 'Subtask', 'UF')
        )

    def test_scopes_lists_projects_per_site_and_never_sends_a_search_string(self):
        # v1 servers' name (v2 renamed it `listJiraProjects`, the fake's default).
        listing = (('cloudId', 'searchString'), lambda a: jira_projects('UF', 'OPS'))
        link = jira_server(getVisibleJiraProjects=listing, listJiraProjects=None)
        listed = self.jira.scopes(link)
        self.assertEqual([(s.value, s.key, s.name) for s in listed],
                         [('UF', 'UF', 'UF web'), ('OPS', 'OPS', 'OPS web')])  # fmt: skip
        self.assertEqual(link.calls[-1], ('getVisibleJiraProjects', {'cloudId': 'cloud-1'}))
        other = {'cloudId': 'cloud-2', 'url': 'https://beta.atlassian.net', 'name': 'Beta'}
        two = jira_server(
            getAccessibleAtlassianResources=((), [SITE, other]),
            listJiraProjects=(('cloudId', 'searchString'), jira_projects('KAN')),
        )  # fmt: skip
        listed = self.jira.scopes(two)
        self.assertEqual([s.value for s in listed], ['acme/KAN', 'beta/KAN'])
        self.assertEqual(
            [self.jira.scope_name(s.value) for s in listed], ['KAN · acme', 'KAN · beta']
        )
        self.assertEqual(self.jira.scope_name('KAN'), 'KAN')
        self.assertEqual([n for n, _ in two.calls if n != 'getAccessibleAtlassianResources'],
                         ['listJiraProjects', 'listJiraProjects'])  # fmt: skip
        for _, args in link.calls + two.calls:
            self.assertNotIn('searchString', args)

    def test_create_uses_task_or_the_first_non_subtask_type(self):
        def made(types):
            link = jira_server(
                listJiraProjectIssueTypesMetadata=(('cloudId', 'projectIdOrKey'), types)
            )
            self.jira.create(link, 'UF', '', 'Login fix', '')
            return link.calls[-1][1]['issueType']

        self.assertEqual(made(jira_types('Bug', 'Task')), 'Task')
        self.assertEqual(made(jira_types('Sub-task*', 'Story', 'Bug')), 'Story')
        self.assertEqual(made(lambda a: RuntimeError('down')), 'Task')
        old = jira_server(  # a v1 server: the pre-rename name
            listJiraProjectIssueTypesMetadata=None,
            getJiraProjectIssueTypesMetadata=(('cloudId', 'projectIdOrKey'), jira_types('Bug')),
        )
        self.jira.create(old, 'UF', '', 't', '')
        self.assertEqual(old.calls[-1][1]['issueType'], 'Bug')
        # v2's plain endpoint may defer both (not "Primary"): no tool → Task, no error.
        bare = jira_server(listJiraProjectIssueTypesMetadata=None)
        self.jira.create(bare, 'UF', '', 't', '')
        self.assertEqual(bare.calls[-1][1]['issueType'], 'Task')
        typed = jira_server()
        self.jira.create(typed, 'UF', 'Bug', 't', '')
        self.assertEqual([n for n, _ in typed.calls if 'Metadata' in n], [])

    def test_comment_uses_the_v2_tool_and_falls_back_to_v1s_name(self):
        link = jira_server()
        self.jira.comment(link, 'UF-1', 'PR: x')
        self.assertEqual(link.calls[-1][0], 'addOrEditJiraIssueComment')
        old = jira_server(addOrEditJiraIssueComment=None, addCommentToJiraIssue=((), {'id': 'c'}))
        self.jira.comment(old, 'UF-1', 'PR: x')
        self.assertEqual(old.calls[-1][0], 'addCommentToJiraIssue')

    def test_an_argument_the_server_does_not_declare_is_dropped(self):
        link = jira_server(
            createJiraIssue=(('cloudId', 'projectKey', 'issueType', 'summary'), {'key': 'UF-2'})
        )
        self.jira.create(link, 'UF', 'Task', 't', 'b')
        self.assertNotIn('description', link.calls[-1][1])

    def test_a_tool_error_is_a_tracker_error(self):
        link = jira_server(
            getJiraIssue=(('issueIdOrKey',), lambda a: RuntimeError('Issue does not exist'))
        )
        with self.assertRaisesRegex(TrackerError, 'does not exist'):
            self.jira.get(link, 'UF-404')


class Bounds(unittest.TestCase):
    def test_a_link_opened_on_a_request_bounds_every_call(self):
        for t in trackers().values():
            creds = {'source': {'name': 's', 'url': 'https://x'}, 'token': 't'}
            link = t.link(creds, 'o/r', 6.0)
            timeout = getattr(link, 'timeout', None) or link._http.timeout.read
            self.assertEqual(timeout, 6.0, t.id)

    def test_jira_picks_the_site_the_scope_names(self):
        other = {'cloudId': 'cloud-2', 'url': 'https://beta.atlassian.net', 'name': 'beta'}
        server = jira_server(
            getAccessibleAtlassianResources=((), {'data': {'resources': [SITE, other]}})
        )
        server.scope = 'beta/UF'
        tracker_for('jira').create(server, 'beta/UF', '', 'T', 'b')
        made = next(a for n, a in server.calls if n == 'createJiraIssue')
        self.assertEqual((made['cloudId'], made['projectKey']), ('cloud-2', 'UF'))
        server.scope = 'gamma/UF'
        with self.assertRaisesRegex(TrackerError, 'no Jira site named gamma'):
            tracker_for('jira').get(server, 'UF-1')


class LinearOps(unittest.TestCase):
    linear = tracker_for('linear')

    def test_get_create_and_comment_map_onto_linears_tools(self):
        link = linear_server()
        self.assertEqual(self.linear.get(link, 'ENG-3').title, 'Title of ENG-3')
        made = self.linear.create(link, 'ENG', '', 'Login fix', '')
        self.assertEqual((made.key, made.title), ('ENG-9', 'Login fix'))
        self.assertEqual(link.calls[-1][1]['team'], 'ENG')
        self.linear.comment(link, 'ENG-9', 'PR: x')
        self.assertEqual(link.calls[-1], ('save_comment', {'issueId': 'ENG-9', 'body': 'PR: x'}))

    def test_an_older_server_names_create_issue(self):
        link = linear_server(
            save_issue=None, create_issue=(('team', 'title'), {'identifier': 'ENG-9'})
        )
        self.assertEqual(self.linear.create(link, 'ENG', '', 't', '').key, 'ENG-9')

    def test_an_issue_with_sub_issues_gets_a_child_by_parent_id(self):
        link = linear_server(
            get_issue=(
                ('id',),
                lambda a: {
                    'identifier': a['id'],
                    'title': 'Checkout',
                    'children': {'nodes': [{'id': 'x'}]},
                },
            )
        )
        parent = self.linear.get(link, 'ENG-1')
        self.assertTrue(parent.takes_children)
        self.assertFalse(self.linear.get(linear_server(), 'ENG-2').takes_children)
        made = self.linear.create_child(link, parent, 'Login fix', 'b')
        self.assertEqual(made.key, 'ENG-9')
        args = link.calls[-1][1]
        self.assertEqual((args['team'], args['parentId']), ('ENG', 'ENG-1'))
        old = linear_server(save_issue=(('team', 'title'), {'identifier': 'ENG-9'}))
        with self.assertRaisesRegex(TrackerError, 'takes no parentId'):
            self.linear.create_child(old, parent, 'Login fix', 'b')


class GithubOps(unittest.TestCase):
    gh = tracker_for('github_issues')

    def test_get_create_comment_over_rest(self):
        fake = FakeGithub({
            'GET /repos/acme/web/issues/42': (200, {'number': 42, 'title': 'Bug', 'html_url': 'https://github.com/acme/web/issues/42'}),
            'POST /repos/acme/web/issues': (201, {'number': 43, 'title': 'New', 'html_url': 'u'}),
            'POST /repos/acme/web/issues/43/comments': (201, {'id': 1}),
        })  # fmt: skip
        link = fake.link()
        self.assertEqual(self.gh.get(link, 'GH-42').title, 'Bug')
        self.assertEqual(self.gh.create(link, 'acme/web', '', 'New', 'b').key, 'GH-43')
        self.assertTrue(json.loads(fake.seen[-1].content)['body'].endswith(CREATED_BY))
        self.gh.comment(link, 'GH-43', 'PR: x')
        self.assertEqual(json.loads(fake.seen[-1].content), {'body': 'PR: x'})
        self.assertFalse([r for r in fake.seen if r.method == 'PATCH'])

    def test_a_child_is_attached_as_a_sub_issue_by_its_id(self):
        fake = FakeGithub({
            'GET /repos/acme/web/issues/42': (200, {'number': 42, 'title': 'Epic', 'sub_issues_summary': {'total': 2}}),
            'POST /repos/acme/web/issues': (201, {'id': 9001, 'number': 44, 'title': 'Child', 'html_url': 'u'}),
            'POST /repos/acme/web/issues/42/sub_issues': (201, {'number': 42}),
        })  # fmt: skip
        link = fake.link()
        parent = self.gh.get(link, 'GH-42')
        self.assertTrue(parent.takes_children)
        self.assertEqual(self.gh.create_child(link, parent, 'Child', 'b').key, 'GH-44')
        self.assertEqual(json.loads(fake.seen[-1].content), {'sub_issue_id': 9001})

    def test_a_refusal_is_a_tracker_error(self):
        link = FakeGithub({}).link()
        with self.assertRaisesRegex(TrackerError, '404'):
            self.gh.get(link, 'GH-1')
        with self.assertRaisesRegex(TrackerError, 'GH-42'):
            self.gh.get(link, '42')


class JiraListing(unittest.TestCase):
    jira = tracker_for('jira')

    def test_a_deferred_tool_is_reached_on_the_all_tools_address(self):
        wide = jira_server(
            listJiraProjectIssueTypesMetadata=(('cloudId', 'projectIdOrKey'), jira_types('Bug'))
        )
        plain = jira_server(wide, listJiraProjects=None, listJiraProjectIssueTypesMetadata=None)
        self.assertEqual([s.value for s in self.jira.scopes(plain)], ['UF'])
        self.jira.create(plain, 'UF', '', 't', '')
        self.assertEqual(plain.calls[-1][1]['issueType'], 'Bug')
        self.assertEqual(set(plain.widened_with), {'tools=all'})
        self.assertEqual([n for n, _ in wide.calls],
                         ['listJiraProjects', 'listJiraProjectIssueTypesMetadata'])  # fmt: skip

    def test_an_unreachable_all_tools_address_is_a_tracker_error_and_create_still_works(self):
        plain = jira_server(listJiraProjects=None, listJiraProjectIssueTypesMetadata=None)
        with self.assertRaisesRegex(TrackerError, 'could not be reached'):
            self.jira.scopes(plain)
        self.assertEqual(self.jira.create(plain, 'UF', '', 't', '').kind, 'Task')

    def test_pages_are_followed_bounded_and_asked_at_a_size(self):
        def paged(last_after, same=False):
            def answer(a):
                start = 0 if same else a.get('startAt', 0)
                keys = [f'P{i}' for i in range(start, start + 50)]
                return {'values': [{'key': k} for k in keys], 'isLast': start >= last_after}

            return jira_server(listJiraProjects=(('cloudId', 'maxResults', 'startAt'), answer))

        link = paged(50)
        self.assertEqual(len(self.jira.scopes(link)), 100)
        sent = [a for n, a in link.calls if n == 'listJiraProjects']
        self.assertEqual(sent, [{'cloudId': 'cloud-1', 'maxResults': 50},
                                {'cloudId': 'cloud-1', 'maxResults': 50, 'startAt': 50}])  # fmt: skip
        endless = paged(10**6)
        self.assertEqual(len(self.jira.scopes(endless)), 250)
        ignored = paged(10**6, same=True)  # a server that ignores startAt
        self.assertEqual(len(self.jira.scopes(ignored)), 50)
        self.assertEqual(sum(n == 'listJiraProjects' for n, _ in ignored.calls), 2)
        token = jira_server(listJiraProjects=(('cloudId', 'nextPageToken'), lambda a: (
            {'values': [{'key': 'B'}]} if a.get('nextPageToken') == 't2'
            else {'values': [{'key': 'A'}], 'nextPageToken': 't2'})))  # fmt: skip
        self.assertEqual([s.value for s in self.jira.scopes(token)], ['A', 'B'])

    def test_one_failing_site_is_skipped_and_keys_stay_bare_when_they_name_their_site(self):
        beta = {'cloudId': 'cloud-2', 'url': 'https://beta.atlassian.net', 'name': 'beta'}

        def two(failing, keys):
            def answer(a):
                return RuntimeError('403') if a['cloudId'] == failing else jira_projects(*keys)

            return jira_server(
                getAccessibleAtlassianResources=((), [SITE, beta]),
                listJiraProjects=(('cloudId',), answer),
            )

        self.assertEqual([s.value for s in self.jira.scopes(two('cloud-2', ['KAN']))], ['KAN'])
        self.assertEqual([s.value for s in self.jira.scopes(two('cloud-1', ['KAN']))], ['beta/KAN'])
        everywhere = jira_server(
            getAccessibleAtlassianResources=((), [SITE, beta]),
            listJiraProjects=(('cloudId',), RuntimeError('403')),
        )
        with self.assertRaisesRegex(TrackerError, '403'):
            self.jira.scopes(everywhere)


class JiraWire(unittest.TestCase):
    """Atlassian's v2 endpoint over the REAL client: the plain address defers the listing
    (not "Primary"); the same address with `?tools=all` lists it."""

    def test_a_deferred_listing_is_found_on_the_all_tools_address(self):
        url, stop = _atlassian_stub()
        self.addCleanup(stop)
        jira = tracker_for('jira')
        with jira.link(
            {'source': {'name': 'Jira', 'url': url, 'transport': 'http'}}, '', 6.0
        ) as link:
            self.assertNotIn('listJiraProjects', link.tools())
            self.assertEqual([(s.value, s.name) for s in jira.scopes(link)], [('KAN', 'Kanban')])
            self.assertEqual(jira.create(link, 'KAN', '', 'Login fix', 'b').key, 'KAN-1')
        self.assertEqual(_STUB_SEEN, [('list', {'cloudId': 'cloud-1', 'maxResults': 50}),
                                      ('create', 'Story')])  # fmt: skip


_STUB_SEEN = []


def _atlassian_stub():
    import contextlib
    import socket
    import threading
    import time

    import uvicorn
    from mcp.server.fastmcp import FastMCP
    from starlette.applications import Starlette

    plain, full = FastMCP('atl'), FastMCP('atl')
    for srv in (plain, full):

        @srv.tool()
        def getAccessibleAtlassianResources() -> str:
            return json.dumps({'data': {'resources': [{**SITE, 'cloudId': 'cloud-1'}]}})

        @srv.tool()
        def createJiraIssue(cloudId: str, projectKey: str, issueType: str, summary: str) -> dict:
            _STUB_SEEN.append(('create', issueType))
            return {'id': '1', 'key': f'{projectKey}-1'}

    @full.tool()
    def listJiraProjects(cloudId: str, maxResults: int = 0, searchString: str = '') -> dict:
        _STUB_SEEN.append(('list', {'cloudId': cloudId, 'maxResults': maxResults}))
        return {'values': [{'key': 'KAN', 'name': 'Kanban'}], 'isLast': True}

    @full.tool()
    def listJiraProjectIssueTypesMetadata(cloudId: str, projectIdOrKey: str) -> dict:
        return jira_types('Subtask*', 'Story')

    apps = plain.streamable_http_app(), full.streamable_http_app()

    @contextlib.asynccontextmanager
    async def both(_app):
        async with plain.session_manager.run(), full.session_manager.run():
            yield

    life = Starlette(lifespan=both)

    async def app(scope, receive, send):
        if scope['type'] != 'http':
            return await life(scope, receive, send)
        return await apps[b'tools=all' in scope['query_string']](scope, receive, send)

    _STUB_SEEN.clear()
    with socket.socket() as s:
        s.bind(('127.0.0.1', 0))
        port = s.getsockname()[1]
    server = uvicorn.Server(uvicorn.Config(app, port=port, log_level='error'))
    threading.Thread(target=server.run, daemon=True).start()
    while not server.started:
        time.sleep(0.05)
    return f'http://127.0.0.1:{port}/mcp', lambda: setattr(server, 'should_exit', True)


@unittest.skipUnless(os.environ.get('VARIC_TRACKER_LIVE'), 'live proof: set VARIC_TRACKER_LIVE=1')
class LiveProof(unittest.TestCase):
    """One real read per tracker. Needs, per tracker: VARIC_LIVE_JIRA_TOKEN + _KEY,
    VARIC_LIVE_LINEAR_TOKEN + _KEY, VARIC_LIVE_GITHUB_TOKEN + _REPO + _KEY. Reads only."""

    def _mcp(self, tid, url):
        token, key = (os.environ.get(f'VARIC_LIVE_{tid.upper()}_{x}') for x in ('TOKEN', 'KEY'))
        if not token:
            self.skipTest(f'no VARIC_LIVE_{tid.upper()}_TOKEN')
        t = tracker_for(tid)
        source = {
            'name': t.name,
            'url': url,
            'auth': {'headers': {'Authorization': f'Bearer {token}'}},
        }
        with t.link({'source': source}, '') as link:
            self.assertEqual(t.get(link, key).key, key)

    def test_jira(self):
        self._mcp('jira', 'https://mcp.atlassian.com/v2/mcp')

    def test_linear(self):
        self._mcp('linear', 'https://mcp.linear.app/mcp')

    def test_github(self):
        token = os.environ.get('VARIC_LIVE_GITHUB_TOKEN')
        if not token:
            self.skipTest('no VARIC_LIVE_GITHUB_TOKEN')
        t = tracker_for('github_issues')
        with t.link({'token': token}, os.environ['VARIC_LIVE_GITHUB_REPO']) as link:
            key = os.environ['VARIC_LIVE_GITHUB_KEY']
            self.assertEqual(t.get(link, key).key, key)


if __name__ == '__main__':
    unittest.main()
