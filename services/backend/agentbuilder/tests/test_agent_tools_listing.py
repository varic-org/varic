"""An agent step can SEE the repository instead of guessing at it — cloud plane.

THIS IS THE PLANE WHERE IT WAS TOTAL. There is no checkout here and no grep, so a step
asked about an unfamiliar repo had exactly one tool — `read_file` — and no way to learn a
path except by trying one. On the first real Slack question against `varic-org/checkout-sim`
the model guessed every directory right and every filename wrong, spent its budget on
404s, answered out of README.md, and told the reader its source paths "returned 404".

What is gated here, in order of what it would cost to get wrong:

1. **A partial tree passed off as a whole repository.** GitHub gives up on very large
   trees and says `truncated` in the payload. Swallowing that flag would produce a
   confident, complete-sounding answer about a repository the step only half saw.
   `TruncationTests`.
2. **A 404 read as "no access".** The recorded failure: a model told the repository could
   not be seen concluded it had none and stopped looking, with every file it wanted one
   correct path away. `NotFoundWordingTests`.
3. **The wrong ref, silently.** A Slack mention carries no branch anywhere, so the ref
   used to be `None` and the trace said "default" — which is not something a reader can
   check. `WhichRefTests`.
4. **The listing not actually reaching the connector.** With no checkout, a tool that
   stopped going through it would be reading nothing at all. `ListFilesToolTests`.

The Anthropic client is patched throughout — no key, no network.
"""

import json
import types
from unittest.mock import patch

from django.test import SimpleTestCase

from ..agent_tools import _tool_schemas
from ..integrations.github import GitHubAccessError, GitHubClient, GitHubConnector
from .test_agent_tools import _Base, _reply, _text, _use


class _Resp:
    def __init__(self, status, payload=None, text=''):
        self.status_code = status
        self._payload = payload
        self.text = text
        self.headers = {}

    def json(self):
        if self._payload is None:
            raise ValueError('no json')
        return self._payload


class _Session:
    """Answers by URL substring and records every URL asked for."""

    def __init__(self, routes):
        self.routes = routes
        self.urls = []

    def get(self, url, headers=None, timeout=None):
        self.urls.append(url)
        for frag, resp in self.routes:
            if frag in url:
                return resp
        return _Resp(404, {'message': 'Not Found'})


def _client(routes):
    return GitHubClient('t', session=_Session(routes))


BLOBS = {
    'sha': 'abc',
    'truncated': False,
    'tree': [
        {'path': 'cart', 'type': 'tree'},
        {'path': 'cart/api.py', 'type': 'blob'},
        {'path': 'cart/checkout.py', 'type': 'blob'},
        {'path': 'orders/schema.sql', 'type': 'blob'},
    ],
}


class ListRepoTreeTests(SimpleTestCase):
    def test_one_call_returns_every_file_under_the_ref(self):
        c = _client([('git/trees', _Resp(200, BLOBS))])
        paths, truncated = c.list_repo_tree('o/r')
        self.assertEqual(paths, ['cart/api.py', 'cart/checkout.py', 'orders/schema.sql'])
        self.assertFalse(truncated)

    def test_tree_entries_are_dropped_because_the_blobs_imply_them(self):
        """A folder row and the files under it are two rows for one fact, and rows are
        the budget this tool spends."""
        paths, _ = _client([('git/trees', _Resp(200, BLOBS))]).list_repo_tree('o/r')
        self.assertNotIn('cart', paths)

    def test_a_path_scopes_the_call_SERVER_side(self):
        """`main:services` asks GitHub for that subtree. Fetching the repository and
        filtering here works on a toy repo and falls over on a monorepo — the point of
        `path` is that the big response is never built."""
        c = _client([('git/trees', _Resp(200, BLOBS))])
        c.list_repo_tree('o/r', 'services', 'main')
        self.assertIn('git/trees/main:services', c.session.urls[0])
        self.assertIn('recursive=1', c.session.urls[0])

    def test_no_ref_asks_for_HEAD_rather_than_inventing_a_branch_name(self):
        c = _client([('git/trees', _Resp(200, BLOBS))])
        c.list_repo_tree('o/r')
        self.assertIn('git/trees/HEAD?', c.session.urls[0])


class TruncationTests(SimpleTestCase):
    def test_githubs_truncated_flag_is_passed_through_not_swallowed(self):
        payload = dict(BLOBS, truncated=True)
        _paths, truncated = _client([('git/trees', _Resp(200, payload))]).list_repo_tree('o/r')
        self.assertTrue(truncated, 'a partial tree that reports as complete is the whole bug')


class NotFoundWordingTests(SimpleTestCase):
    def test_a_visible_repo_makes_a_404_a_fact_about_the_PATH(self):
        """The recorded failure: 'GitHub cannot see that repository' was said about a repo
        that was plainly visible, and the model concluded it had no access at all."""
        c = _client(
            [('git/trees', _Resp(404, {'message': 'Not Found'})), ('repos/o/r', _Resp(200, {}))]
        )
        with self.assertRaises(GitHubAccessError) as caught:
            c.list_repo_tree('o/r', 'servces')
        msg = str(caught.exception)
        self.assertIn('is visible', msg)
        self.assertIn('PATH', msg)
        self.assertIn('servces', msg)
        self.assertNotIn('no access', msg)

    def test_it_also_covers_a_path_that_is_a_FILE(self):
        c = _client(
            [('git/trees', _Resp(404, {'message': 'Not Found'})), ('repos/o/r', _Resp(200, {}))]
        )
        with self.assertRaises(GitHubAccessError) as caught:
            c.list_repo_tree('o/r', 'README.md')
        self.assertIn('file rather than a folder', str(caught.exception))

    def test_a_repo_it_really_cannot_see_still_says_so(self):
        """The disambiguation must not turn a genuine access problem into a path typo."""
        c = _client([('git/trees', _Resp(404, {'message': 'Not Found'}))])
        with self.assertRaises(GitHubAccessError) as caught:
            c.list_repo_tree('o/r')
        self.assertIn('cannot see', str(caught.exception))


class ConnectorSeamTests(SimpleTestCase):
    def test_the_listing_goes_through_the_same_read_source_seam_as_read_file(self):
        conn = GitHubConnector(_client([('git/trees', _Resp(200, BLOBS))]))
        paths, truncated = conn.read_source('repo.tree', {'repo': 'o/r', 'path': '', 'ref': None})
        self.assertEqual(paths[0], 'cart/api.py')
        self.assertFalse(truncated)


class ToolCatalogOfferTests(SimpleTestCase):
    def test_this_plane_advertises_the_listing_it_can_execute(self):
        names = [t['name'] for t in _tool_schemas(['read_file', 'list_files'])]
        self.assertEqual(sorted(names), ['list_files', 'read_file'])

    def test_the_listing_needs_no_argument_on_the_wire(self):
        schema = next(t for t in _tool_schemas(['list_files']))['input_schema']
        self.assertEqual(schema.get('required', []), [])


class ListFilesToolTests(_Base):
    """The tool as a step actually calls it, through the loop and the connector."""

    def _listing(self, tree, cfg=None, replies=None):
        reads = []

        def read_source(source_id, params, connection=None):
            reads.append((source_id, dict(params)))
            if source_id == 'repo.tree':
                return tree
            return 'FILE BODY'

        connector = types.SimpleNamespace(
            read_source=read_source,
            client=types.SimpleNamespace(
                get_pr_meta=lambda repo, n: {'head': {'ref': 'feat/x'}},
                default_branch=lambda repo: 'main',
            ),
        )
        from .. import run_builder
        from .test_agent_tools import _FakeAnthropic

        ctx = self._ctx(cfg or {'tools': json.dumps(['list_files']), 'input': {}})
        client = _FakeAnthropic(
            replies
            or [
                _reply([_use('t1', 'list_files', path='services')], stop_reason='tool_use'),
                _reply([_text('now I know the paths')]),
            ]
        )
        exec_ = run_builder.AgentExec(self.project, lambda cid=None: connector)
        with patch('anthropic.Anthropic', return_value=client):
            out = exec_.run(ctx)
        return out, ctx, client, reads

    def test_it_reaches_the_connector_and_hands_the_model_real_paths(self):
        out, _ctx, client, reads = self._listing(
            (['cart/api.py', 'cart/checkout.py', 'orders/schema.sql'], False)
        )
        self.assertEqual(reads[0][0], 'repo.tree')
        self.assertEqual(reads[0][1]['path'], 'services')
        result = client.messages.calls[1]['messages'][-1]['content'][0]['content']
        self.assertIn('services/cart/checkout.py', result)
        self.assertNotIn('is_error', client.messages.calls[1]['messages'][-1]['content'][0])
        self.assertEqual(out['output'], 'now I know the paths')

    def test_a_truncated_tree_is_declared_incomplete_to_the_model(self):
        _out, _ctx, client, _reads = self._listing((['a.py'], True))
        result = client.messages.calls[1]['messages'][-1]['content'][0]['content']
        self.assertTrue(result.startswith('INCOMPLETE:'))
        self.assertIn('too large', result)
        self.assertIn('`path`', result, 'a bound must name the move that fixes it')

    def test_a_complete_tree_says_nothing_about_being_incomplete(self):
        _out, _ctx, client, _reads = self._listing((['a.py'], False))
        result = client.messages.calls[1]['messages'][-1]['content'][0]['content']
        self.assertNotIn('INCOMPLETE', result)

    def test_the_call_lands_on_the_trace_with_what_it_found(self):
        _out, ctx, _client, _reads = self._listing((['a.py', 'b.py'], True))
        row = next(e for e in ctx.trace if e.get('tool') == 'list_files')
        self.assertEqual(row['files'], 2)
        self.assertTrue(row['truncated'])
        self.assertEqual(row['repo'], 'o/r')

    def test_a_connector_failure_comes_back_as_a_RESULT_not_a_dead_step(self):
        """A step that has already read five files must not lose all of it because the
        sixth call failed."""

        def blow_up(source_id, params, connection=None):
            raise GitHubAccessError('boom')

        connector = types.SimpleNamespace(
            read_source=blow_up,
            client=types.SimpleNamespace(default_branch=lambda repo: 'main'),
        )
        from .. import run_builder
        from .test_agent_tools import _FakeAnthropic

        ctx = self._ctx({'tools': json.dumps(['list_files']), 'input': {}})
        client = _FakeAnthropic(
            [
                _reply([_use('t1', 'list_files')], stop_reason='tool_use'),
                _reply([_text('I could not list it')]),
            ]
        )
        exec_ = run_builder.AgentExec(self.project, lambda cid=None: connector)
        with patch('anthropic.Anthropic', return_value=client):
            out = exec_.run(ctx)
        block = client.messages.calls[1]['messages'][-1]['content'][0]
        self.assertTrue(block['is_error'])
        self.assertIn('list_files failed', block['content'])
        self.assertEqual(out['output'], 'I could not list it')


class WhichRefTests(_Base):
    """Task 2: the ref stops being an accident of falling through."""

    def _run_with(self, cfg, client_ns):
        from .. import run_builder
        from .test_agent_tools import _FakeAnthropic

        reads = []
        connector = types.SimpleNamespace(
            read_source=lambda sid, p, connection=None: (reads.append(dict(p)), 'BODY')[1],
            client=client_ns,
        )
        ctx = self._ctx(cfg)
        client = _FakeAnthropic(
            [
                _reply([_use('t1', 'read_file', path='a.py')], stop_reason='tool_use'),
                _reply([_text('ok')]),
            ]
        )
        exec_ = run_builder.AgentExec(self.project, lambda cid=None: connector)
        with patch('anthropic.Anthropic', return_value=client):
            exec_.run(ctx)
        target = next(e for e in ctx.trace if e['kind'] == 'tools_target')
        return target, reads

    def test_a_payload_with_no_branch_anywhere_names_the_default_branch(self):
        """A Slack mention carries no branch — not in the config, not in the input, not
        on the trigger. 'default' is not something a reader can check; `main` is."""
        target, reads = self._run_with(
            {'tools': ['read_file'], 'input': {'question': 'what does checkout do?'}},
            types.SimpleNamespace(default_branch=lambda repo: 'main'),
        )
        self.assertEqual(target['ref'], 'main')
        self.assertIn("repository's default branch", target['ref_from'])
        self.assertEqual(reads[0]['ref'], 'main')

    def test_a_branch_on_the_input_still_wins_and_the_trace_says_where_it_came_from(self):
        target, reads = self._run_with(
            {'tools': ['read_file'], 'input': {'branch': 'feat/thing'}},
            types.SimpleNamespace(default_branch=lambda repo: 'main'),
        )
        self.assertEqual(target['ref'], 'feat/thing')
        self.assertIn('input', target['ref_from'])
        self.assertEqual(reads[0]['ref'], 'feat/thing')

    def test_a_pr_number_still_pins_the_head_and_is_named_as_such(self):
        target, _reads = self._run_with(
            {'tools': ['read_file'], 'input': {'pr_number': 7}},
            types.SimpleNamespace(
                get_pr_meta=lambda repo, n: {'head': {'ref': 'feat/x'}},
                default_branch=lambda repo: 'main',
            ),
        )
        self.assertEqual(target['ref'], 'feat/x')
        self.assertIn('head branch', target['ref_from'])

    def test_a_default_branch_that_cannot_be_named_falls_back_and_SAYS_so(self):
        """Naming the ref is a nicety; failing to name it may never fail the step. It
        reads the implicit default exactly as before and reports that it is unnamed."""

        def boom(repo):
            raise RuntimeError('network')

        target, reads = self._run_with(
            {'tools': ['read_file'], 'input': {}},
            types.SimpleNamespace(default_branch=boom),
        )
        self.assertEqual(target['ref'], 'default')
        self.assertIn('name unknown', target['ref_from'])
        self.assertIsNone(reads[0]['ref'])
