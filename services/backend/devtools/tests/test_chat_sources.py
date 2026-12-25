"""Cloud chat consults the project's connections — ALL of them unless the composer's sources
picker narrowed the send — through a THREE-TOOL CATALOG, and says which
(GENERAL_CHAT_SPLIT_PLAN Phase 2, D1 + "Any model" — R408 proposal; picker and catalog:
Ashwani 2026-09-23), on the owned vendor loop.

DB-GATED: Django TestCases needing the Postgres `db` host.
Run: infra/scripts/backend_tests.sh devtools.tests.test_chat_sources

Same harness as test_chat_vendor_rounds (both dark-launch keys lit, `tool_round` patched),
plus `llm_core.sources.build` patched at the module attribute the adapter reads, so nothing
dials.

WHAT THE ROUND CARRIES — the decision this suite exists for. A server's own tools NEVER
join the round. Chat offers three meta-tools on every dialect — `sources()`,
`source_tools(source)`, `source_call(source, tool, args)` — the same shape as a
deferred-tool catalog: ~300 tokens idle, full detail only for the one server the model
actually needs. Direct exposure is not affordable: one real connected server is 114 tools
(Better Stack), 45 (GitHub), 33 (Honeycomb), and full JSON Schema for all of them is ~23k
tokens in every request, which drowns a small open-weight model and costs Claude for
nothing. The catalog must be IDENTICAL here, on the Claude SDK path and on the later stdio
proxy, because "it should run on any model, even open weight" is the requirement.

Also pinned: every agentbuilder connection is offered (no filter), the model is told what
it may ask, the done frame says what was consulted, and the runtime is closed. The
Anthropic streaming path is the same turn (`api_chat_stream.generate()`); it is not driven
here because its client is not a seam a test can hand a runtime through — the vendor loop is.
"""

import json
from unittest.mock import patch

from django.test import TestCase

from agentbuilder.models import Connection
from integrations.database import postgres
from integrations.database._fakes import Conn, Cursor, FakePostgres
from llm_core.providers.vendor_tools import RoundResult

from ..factories import public_dns
from ..prompts import assemble_system_prompt
from .test_chat_vendor_rounds import _Base, _final_result

_dns = public_dns()
setUpModule, tearDownModule = _dns.start, _dns.stop

#: The whole tool surface a sourced chat turn offers, on every dialect.
CATALOG = ('sources', 'source_tools', 'source_call')


def _asks(name, args):
    """A round in which the model calls one catalog tool."""
    return RoundResult(
        'let me look',
        [{'id': 't0', 'name': name, 'input': args}],
        'tool_use',
        'gpt-6.1-terra',
        100,
        10,
    )


class _Runtime:
    def __init__(self, sources):
        self._names = [s['name'] for s in sources]
        self.calls = []
        self.closed = False
        self._unreached = []
        self.dialled = {}  # `SourcesRuntime.dialled`: nothing here dials a row

    def names(self):
        return list(self._names)

    def offered(self):
        return [{'name': n, 'engine': ''} for n in self._names]

    def sources(self):
        """Name + one line each — what the `sources()` meta-tool renders."""
        return [{'name': n, 'description': f'the {n} server'} for n in self._names]

    def tools(self):
        """The servers' OWN tools, namespaced. Chat never offers these; the catalog reads
        them to answer `source_tools`."""
        return [
            {
                'name': f'{n}__{t}',
                'source': n,
                'description': f'{t} the {n}',
                'input_schema': {
                    'type': 'object',
                    'properties': {'q': {'type': 'string'}},
                    'required': ['q'],
                },
            }
            for n in self._names
            for t in ('search', 'tail')
        ]

    def unreached(self):
        return list(self._unreached)

    def add_unreached(self, rows):
        """The resolver's own drops, folded in — `SourcesRuntime.add_unreached`. KEPT, so a
        drop the adapter hands over reaches the brief and the account as it does for real."""
        self._unreached.extend(rows)

    def refused(self):
        return []

    def note_protocol(self, name, reason, followed=True):
        """HOW the model asked, when that was not the native tool-calling wire — Phase 2c.
        A fake that cannot take the note is standing in for a runtime the loop cannot tell
        which way it went."""
        self._protocol = {'name': name, 'reason': reason, 'followed': followed}

    def protocol(self):
        return dict(getattr(self, '_protocol', None) or {}) or None

    def call_log(self):
        """Every call this turn made — what the reader's account renders. Empty here: the
        suites that use this fake are about the SEAM, not about what a server was asked."""
        return []

    def report(self):
        return {'calls': 0, 'seconds': 0, 'tools': []}

    def call(self, name, args):
        self.calls.append((name, args))
        return f'{name} answered', False

    def close(self):
        self.closed = True

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()


class _CloudSourced(_Base):
    """Two source-shaped connections, `build` faked, one lit vendor round. No tests of its own."""

    def setUp(self):
        super().setUp()
        dns = public_dns()
        dns.start()
        self.addCleanup(dns.stop)
        self._add_openai_key()
        self.ids = {}
        for name in ('logs', 'metrics'):
            row = Connection.objects.create(
                project=self.project,
                owner=self.user,
                integration='http',
                name=name,
                public_config={'transport': 'http', 'url': f'https://{name}.test/mcp'},
            )
            self.ids[name] = str(row.id)
        self.built = []
        patcher = patch('llm_core.sources.build', side_effect=self._build)
        patcher.start()
        self.addCleanup(patcher.stop)

    def _build(self, sources, caps, emit, not_reached=(), **kw):
        runtime = _Runtime(sources)
        self.built.append((sources, runtime))
        return runtime

    def _turn(self, expect=200, rounds=(), **extra):
        """One turn; `rounds` are the tool rounds the model runs before its final answer."""
        with (
            patch(
                'llm_core.providers.vendor_tools.tool_round',
                side_effect=[*rounds, _final_result()],
            ) as round_,
        ):
            resp = self._post(
                {'message': 'how many users used intercept in the last 30 days?', **extra}
            )
        # A 200 is streaming (drained by `_post`); anything else has a plain body.
        body = resp.consumed_body if hasattr(resp, 'consumed_body') else resp.content
        self.assertEqual(resp.status_code, expect, body[:300])
        return resp, round_

    @staticmethod
    def _offered(round_):
        return [t['name'] for t in round_.call_args.args[4]]

    @staticmethod
    def _results(round_):
        """Every tool result the loop fed back, as one string — the messages list is
        mutated in place, so the last call's copy is the whole turn."""
        out = []
        for message in round_.call_args.args[3]:
            content = message.get('content')
            if not isinstance(content, list):
                continue
            for block in content:
                if isinstance(block, dict) and block.get('type') == 'tool_result':
                    out.append(str(block.get('content', '')))
        return '\n'.join(out)


class CloudChatSourcesTest(_CloudSourced):
    def test_the_catalog_tools_join_the_round_and_a_servers_own_tools_do_not(self):
        _resp, round_ = self._turn()
        self.assertEqual(len(self.built), 1, 'the turn did not build a sources runtime')
        self.assertEqual([s['name'] for s in self.built[0][0]], ['logs', 'metrics'])
        names = self._offered(round_)
        self.assertIn('read_file', names, 'the code tools are untouched')
        for meta in CATALOG:
            self.assertIn(meta, names, f'{meta} is not offered — the catalog is the surface')
        self.assertNotIn('logs__search', names, "a server's own tools never enter the round")
        self.assertNotIn('metrics__search', names)

    def test_the_model_is_told_which_sources_it_may_ask(self):
        _resp, round_ = self._turn()
        self.assertIn(
            'SOURCES you may ask, by name: logs, metrics', round_.call_args.kwargs['system']
        )

    def test_the_done_frame_names_what_was_consulted(self):
        resp, _round = self._turn()
        done = self._frames(resp)[-1]
        self.assertTrue(done.get('done'))
        self.assertEqual(
            done.get('sources', {}).get('used'), []
        )  # offered, never called: not consulted

    def test_the_runtime_is_closed_when_the_turn_ends(self):
        self._turn()
        self.assertTrue(self.built, 'the turn did not build a sources runtime')
        self.assertTrue(self.built[0][1].closed)


class TheCatalogRunsOnTheCloudPlane(_CloudSourced):
    """The three meta-tools, driven the way a model drives them: a tool round, then the
    answer. What comes back is the runtime's own words — the catalog adds no verdict."""

    def test_source_call_runs_one_tool_through_the_runtime_under_its_namespaced_name(self):
        _resp, round_ = self._turn(
            rounds=[
                _asks('source_call', {'source': 'logs', 'tool': 'search', 'args': {'q': 'boom'}})
            ]
        )
        self.assertTrue(self.built, 'the turn did not build a sources runtime')
        self.assertEqual(self.built[0][1].calls, [('logs__search', {'q': 'boom'})])
        self.assertIn('logs__search answered', self._results(round_))

    def test_an_unknown_source_comes_back_as_a_sentence_naming_it_not_an_exception(self):
        resp, round_ = self._turn(
            rounds=[_asks('source_call', {'source': 'sentry', 'tool': 'search', 'args': {}})]
        )
        self.assertTrue(self.built, 'the turn did not build a sources runtime')
        text = self._results(round_)
        self.assertIn('sentry', text)
        self.assertIn('logs', text, 'a refusal names the sources that DO exist')
        self.assertEqual(self.built[0][1].calls, [], 'an unknown source may not be dialled')
        self.assertTrue(self._frames(resp)[-1].get('done'), 'the turn still answers')

    def test_sources_lists_every_connection_with_its_one_line_description(self):
        _resp, round_ = self._turn(rounds=[_asks('sources', {})])
        text = self._results(round_)
        self.assertIn('the logs server', text)
        self.assertIn('the metrics server', text)
        self.assertNotIn('input_schema', text, 'the listing carries no schemas')

    def test_source_tools_lists_that_servers_tools_and_not_the_others(self):
        _resp, round_ = self._turn(rounds=[_asks('source_tools', {'source': 'logs'})])
        text = self._results(round_)
        self.assertIn('search', text)
        self.assertIn('tail', text)
        self.assertNotIn('metrics', text, 'a source_tools answer is one server only')


class SourcesAreSelectablePerSend(_CloudSourced):
    """The composer's picker: `sources` on the request is the selection — absent means every
    connection (the inherited tests), a list means exactly those ids, `[]` means none."""

    def test_a_selection_builds_the_runtime_from_exactly_those_connections(self):
        _resp, round_ = self._turn(sources=[self.ids['metrics']])
        self.assertEqual(len(self.built), 1, 'the turn did not build a sources runtime')
        self.assertEqual([s['name'] for s in self.built[0][0]], ['metrics'])
        # The round's tool list does not move with the selection — the catalog is fixed;
        # what narrows is what `sources()` can name and `source_call` can reach.
        for meta in CATALOG:
            self.assertIn(meta, self._offered(round_))
        self.assertNotIn('metrics__search', self._offered(round_))

    def test_a_selection_narrows_what_the_catalog_can_name(self):
        _resp, round_ = self._turn(sources=[self.ids['metrics']], rounds=[_asks('sources', {})])
        text = self._results(round_)
        self.assertIn('metrics', text)
        self.assertNotIn('logs', text, 'an unselected connection is not in the catalog')

    def test_an_empty_selection_builds_no_runtime_and_says_so(self):
        resp, _round = self._turn(sources=[])
        self.assertEqual(self.built, [], 'nothing was selected, nothing may be dialled')
        self.assertEqual(self._frames(resp)[-1].get('sources', {}).get('used'), [])

    def test_an_id_that_is_not_this_projects_is_a_400_naming_it(self):
        resp, round_ = self._turn(expect=400, sources=[self.ids['logs'], '999'])
        self.assertIn('999', resp.json()['detail'])
        round_.assert_not_called()
        self.assertEqual(self.built, [])

    def test_the_selection_persists_on_the_conversation(self):
        resp, _round = self._turn()
        cid = self._frames(resp)[-1]['conversation_id']
        r = self.client.patch(
            f'/api/devtools/conversations/{cid}/?project_id={self.project.id}',
            data=json.dumps({'sources': [self.ids['logs']]}),
            content_type='application/json',
        )
        self.assertEqual(r.status_code, 200, r.content[:300])
        self.assertEqual(r.json().get('sources'), [self.ids['logs']])


class ADatabaseIsOneOfTheTickableRows(_CloudSourced):
    """The picker lists the project's databases beside its sources (R459), so a send can
    carry a database id. A database is QUERIED, never dialled: its id narrows what
    `query_database` may reach and must not surface as a source that could not be reached."""

    PHANTOM = 'not a connection of this project'

    def setUp(self):
        super().setUp()
        row = Connection.objects.create(
            project=self.project,
            owner=self.user,
            integration='database',
            name='warehouse',
            public_config={'engine': 'postgres', 'host': 'db.test', 'database': 'app'},
        )
        self.ids['warehouse'] = str(row.id)

    def test_a_source_and_a_database_ticked_together_leave_nothing_unreached(self):
        resp, round_ = self._turn(sources=[self.ids['logs'], self.ids['warehouse']])
        self.assertEqual([s['name'] for s in self.built[0][0]], ['logs'])
        told = round_.call_args.kwargs['system']
        self.assertIn('DATABASES you can query, by name: warehouse', told)
        self.assertNotIn(self.PHANTOM, told)
        account = self._frames(resp)[-1]['sources']
        self.assertEqual(account.get('used'), [])  # offered, never called: not consulted
        self.assertNotIn('unreached', account)

    def test_an_unticked_database_is_not_offered(self):
        ledger = Connection.objects.create(
            project=self.project,
            owner=self.user,
            integration='database',
            name='ledger',
            public_config={'engine': 'postgres', 'host': 'db2.test', 'database': 'app'},
        )
        conn = Conn(Cursor())
        driver = FakePostgres(conn)
        ask = lambda name: _asks('query_database', {'connection': name, 'sql': 'select 1'})  # noqa: E731
        with patch.object(postgres, '_driver', lambda: driver):
            _resp, round_ = self._turn(
                sources=[self.ids['logs'], str(ledger.id)], rounds=[ask('warehouse')]
            )
            self.assertNotIn('warehouse', round_.call_args.kwargs['system'])
            self.assertIn(
                'DATABASES you can query, by name: ledger', round_.call_args.kwargs['system']
            )
            # The dispatch itself refuses the unticked one: nothing is dialled for it.
            self.assertIsNone(driver.connect_kwargs, 'an unticked database was queried')
            self.assertIn('Sources', self._results(round_))
            _resp, round_ = self._turn(
                sources=[self.ids['logs'], str(ledger.id)], rounds=[ask('ledger')]
            )
            self.assertEqual(conn.rollbacks, 1, 'the ticked database did not answer')
            self.assertIn('ledger — ', self._results(round_))

    def test_a_database_ticked_alone_is_offered_and_nothing_is_dialled(self):
        resp, round_ = self._turn(sources=[self.ids['warehouse']])
        self.assertEqual(self.built, [], 'a database is not a source — nothing to dial')
        told = round_.call_args.kwargs['system']
        self.assertIn('DATABASES you can query, by name: warehouse', told)
        self.assertNotIn(self.PHANTOM, told)
        self.assertNotIn('unreached', self._frames(resp)[-1].get('sources') or {})


class ChatIsToldItIsReadOnly(TestCase):
    def test_the_system_prompt_forbids_calling_a_tool_that_writes(self):
        text = assemble_system_prompt(project_root=None).lower()
        self.assertTrue(
            'never call a tool that writes' in text,
            'the chat system prompt carries no "never call a tool that writes" rule',
        )

    def test_the_rule_says_what_sql_can_and_cannot_do(self):
        # Phase 3 put a SQL tool on this surface, and the rule above is about tools a model
        # must CHOOSE not to call. `query_database` is the opposite case — the engine opens
        # the session read-only and rolls the transaction back — so the prompt says what will
        # happen rather than asking for compliance: a model that does not know spends a round
        # proving it and reads the refusal as the database being broken.
        text = ' '.join(assemble_system_prompt(project_root=None).lower().split())
        self.assertIn('sql is reading, and only reading', text)
        self.assertIn('read-only transaction that is always rolled back', text)
        self.assertIn('write the select that answers the question', text)
