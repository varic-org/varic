"""WHAT THE PERSON IS TOLD about a turn's sources — `facts.account`, `brief`'s twin (R410).

Run from services/:
    python -m unittest llm_core.sources.tests.test_account -v

`brief` tells the MODEL what it may ask, at the top of the turn. `account` tells the
READER what actually happened, off the same runtime, at the end of it — which sources
answered, which tools were withheld and why, which servers could not be reached, and what
was asked of each. The two must read the same runtime or the answer's account and the
model's own instructions can disagree.

THE EMPTY CASE IS THE CONTRACT. A turn with nothing to report produces exactly
`{'used': [...]}` — the frame that shipped before any of this — so every byte-pinned done
frame is untouched and a project whose sources all answered is not handed three empty
lists to render.
"""

import unittest

from ..facts import account
from ..names import namespaced
from ..runtime import Budget, Server, SourcesRuntime

SEARCH, DELETE = (namespaced('logs', t) for t in ('search', 'delete_issue'))


class _Session:
    def __init__(self, name, tools, fail=None):
        self.name = name
        self._tools = tools
        self.closed = False
        self._fail = fail

    def tools(self):
        return list(self._tools)

    def call(self, name, args, timeout):
        if self._fail is not None:
            raise self._fail
        return f'{name} ran', False

    def close(self):
        self.closed = True


def _spec(name, **hints):
    return {
        'name': name,
        'description': '',
        'input_schema': {'type': 'object'},
        'annotations': hints,
    }


def _runtime(sessions, emit=lambda _e: None, **kw):
    servers = [Server(s.name, s, s.tools()) for s in sessions]
    return SourcesRuntime(servers, Budget(60, 600), 30, emit, **kw)


class ATurnWithNothingToReport(unittest.TestCase):
    def test_the_account_is_exactly_todays_frame(self):
        runtime = _runtime([_Session('logs', [_spec('search')])])
        self.assertEqual(account(runtime), {'used': []})

    def test_a_source_offered_and_never_called_was_not_consulted(self):
        """e2e C4: MongoDB was connected, the model read only the SQL databases, and the
        answer still said "Sources consulted · 3" with MongoDB among them. A database the
        person sees there is one the answer read, the rule a SQL database already follows."""
        runtime = _runtime(
            [_Session('orders', [_spec('find')]), _Session('logs', [_spec('search')])]
        )
        runtime.call(SEARCH, {})
        got = account(runtime)
        self.assertEqual(got['used'], ['logs'])
        self.assertEqual([c['source'] for c in got['calls']], ['logs'])

    def test_a_turn_that_reached_no_source_still_says_used(self):
        self.assertEqual(account(_runtime([])), {'used': []})


class TheWithheldToolIsNamed(unittest.TestCase):
    def test_a_destructive_tool_appears_by_name_with_its_reason(self):
        runtime = _runtime(
            [_Session('logs', [_spec('search'), _spec('delete_issue', destructiveHint=True)])],
            read_only=True,
        )
        runtime.call(SEARCH, {})
        got = account(runtime)
        self.assertEqual(got['used'], ['logs'])
        self.assertEqual([r['name'] for r in got['refused']], [DELETE])
        self.assertIn('destructive', got['refused'][0]['reason'])

    def test_a_workflow_runtime_withholds_nothing_and_says_nothing(self):
        runtime = _runtime(
            [_Session('logs', [_spec('delete_issue', destructiveHint=True)])],
        )
        self.assertNotIn('refused', account(runtime))


class ASourceThatWasNotReached(unittest.TestCase):
    def test_the_resolvers_own_drops_come_first_and_the_runtimes_second(self):
        session = _Session('logs', [_spec('search')], fail=RuntimeError('refused the connection'))
        runtime = _runtime([session])
        runtime.add_unreached([{'name': 'crm', 'reason': 'not connected'}])
        runtime.call(SEARCH, {})  # one failure is enough: the server is gone
        got = account(runtime)
        self.assertEqual(got['used'], [], 'a dropped server is not in `used`')
        self.assertEqual([u['name'] for u in got['unreached']], ['crm', 'logs'])
        self.assertIn('refused the connection', got['unreached'][1]['reason'])

    def test_a_dropped_server_is_never_silently_absent(self):
        """The failure this exists for: the server vanishes from `used` the moment it is
        dropped, and without `unreached` the reader would see an answer built on fewer
        sources than they ticked and nothing saying so."""
        runtime = _runtime([])
        runtime.add_unreached([{'name': 'crm', 'reason': 'not connected'}])
        self.assertEqual(
            account(runtime),
            {'used': [], 'unreached': [{'name': 'crm', 'reason': 'not connected'}]},
        )


class WhatEachSourceWasAsked(unittest.TestCase):
    def test_every_call_is_one_row_naming_its_source_its_tool_and_its_cost(self):
        runtime = _runtime([_Session('logs', [_spec('search')])])
        runtime.call(SEARCH, {'q': 'boom'})
        runtime.call(SEARCH, {'q': 'again'})
        calls = account(runtime)['calls']
        self.assertEqual([(c['source'], c['tool']) for c in calls], [('logs', 'search')] * 2)
        for call in calls:
            self.assertIsInstance(call['ms'], int)
            self.assertGreaterEqual(call['ms'], 0)

    def test_the_tool_is_the_servers_own_name_never_the_wire_name(self):
        """The reader sees `logs · search`, not `logs__search` — the row already carries
        its source, so nobody has to split a wire name to find out where it came from."""
        runtime = _runtime([_Session('logs', [_spec('search')])])
        runtime.call(SEARCH, {})
        self.assertEqual(account(runtime)['calls'][0]['tool'], 'search')

    def test_a_refused_call_is_not_a_call(self):
        runtime = _runtime(
            [_Session('logs', [_spec('delete_issue', destructiveHint=True)])], read_only=True
        )
        runtime.call(DELETE, {})
        self.assertNotIn('calls', account(runtime), 'nothing was asked of the server')


class WhichWayTheTurnWent(unittest.TestCase):
    """Phase 2c. A turn on a server that cannot emit tool calls reaches its sources through
    a PROMPTED protocol — the three catalog calls described in prose and asked for as a
    fenced JSON block. Its reliability is not the native path's, so a person reading a
    number off the answer has to be able to see which way it came."""

    def test_a_native_turn_says_nothing_about_a_protocol(self):
        """The absent key IS 'native'. Inventing `protocol: native` would move every
        byte-pinned done frame to say a thing that has always been true."""
        self.assertNotIn('protocol', account(_runtime([_Session('logs', [_spec('search')])])))

    def test_a_prompted_turn_names_the_protocol_and_the_reason(self):
        runtime = _runtime([_Session('logs', [_spec('search')])])
        runtime.note_protocol('prompted', 'this server cannot emit tool calls')
        self.assertEqual(
            account(runtime)['protocol'],
            {
                'name': 'prompted',
                'reason': 'this server cannot emit tool calls',
                'followed': True,
            },
        )

    def test_a_protocol_the_model_did_not_follow_says_so(self):
        runtime = _runtime([_Session('logs', [_spec('search')])])
        runtime.note_protocol('prompted', 'the model did not answer with a call', followed=False)
        runtime.call(SEARCH, {})
        got = account(runtime)
        self.assertFalse(got['protocol']['followed'])
        self.assertEqual(got['used'], ['logs'], 'the sources are still what they were')


class ADatabaseReadJoinsTheSameAccount(unittest.TestCase):
    """A CONNECTED DATABASE IS NOT A SOURCE — nothing is dialled, there is no handshake and
    no tool list — but it is one of the places an answer's data can come from, and that is
    the question this key answers. So a read joins `used`, `calls` and `unreached` rather
    than opening a second structure a person would have to compare against this one
    (GENERAL_CHAT_SPLIT Phase 3 — R410).
    """

    def setUp(self):
        from integrations.database import chat_tool

        self.db = chat_tool.Databases(
            [
                {
                    'id': 1,
                    'name': 'app db',
                    'integration': 'database',
                    'enabled': True,
                    'public_config': {},
                    'secret_config': {},
                }
            ]
        )

    def _read(self, ms=120, reason=''):
        self.db.calls.append(
            {'source': 'app db', 'tool': 'read-only query', 'ms': ms, 'reason': reason}
        )

    def test_a_turn_with_only_a_database_still_has_an_account(self):
        self._read()
        got = account(None, self.db)
        self.assertEqual(got['used'], ['app db'])
        self.assertEqual(got['calls'], [{'source': 'app db', 'tool': 'read-only query', 'ms': 120}])
        self.assertNotIn('refused', got)

    def test_it_says_the_read_was_read_only_where_a_source_says_its_tool(self):
        # The `tool` slot carries the SERVER's own tool name for a source; for a database it
        # carries the mechanism, because "read-only query" is the fact a person reading a
        # number off this answer actually needs.
        self._read()
        self.assertEqual(account(None, self.db)['calls'][0]['tool'], 'read-only query')

    def test_a_source_and_a_database_are_one_list_in_that_order(self):
        runtime = _runtime([_Session('logs', [_spec('search')])])
        runtime.call(SEARCH, {})
        self._read()
        got = account(runtime, self.db)
        self.assertEqual(got['used'], ['logs', 'app db'])
        self.assertEqual([c['source'] for c in got['calls']], ['logs', 'app db'])

    def test_a_database_that_could_not_answer_is_unreached_with_its_reason(self):
        self._read(reason='could not reach the database named on the connection')
        got = account(None, self.db)
        self.assertEqual(got['used'], [])
        self.assertEqual(
            got['unreached'],
            [{'name': 'app db', 'reason': 'could not reach the database named on the connection'}],
        )
        self.assertNotIn('calls', got, 'a call that ran nothing is not a call row')

    def test_a_turn_that_queried_nothing_adds_nothing(self):
        runtime = _runtime([_Session('logs', [_spec('search')])])
        self.assertEqual(account(runtime, self.db), account(runtime))

    def test_a_prompted_databases_only_turn_still_names_its_protocol(self):
        self.db.note_protocol('prompted', 'this server cannot emit tool calls')
        self._read()
        self.assertEqual(account(None, self.db)['protocol']['name'], 'prompted')


class TheWebJoinsTheSameAccount(unittest.TestCase):
    def web(self, *pages):

        from llm_core.web import Web

        it = iter(pages)
        web = Web(fetch=lambda url, *, max_chars: next(it))
        for page in pages:
            web.run('web_fetch', {'url': page.url})
        return web

    def test_a_page_read_names_the_web_and_the_site(self):
        from setup_core.webread import Page

        got = account(None, web=self.web(Page('https://docs.example.com/a', 200, 'x', False)))
        self.assertEqual(got['used'], ['Web'])
        self.assertEqual([c['tool'] for c in got['calls']], ['read docs.example.com'])
        self.assertNotIn('unreached', got)

    def test_a_web_that_only_failed_is_unreached_with_its_reason(self):
        from setup_core.webread import Page

        got = account(None, web=self.web(Page('http://10.0.0.1/', 0, '', False, 'private', True)))
        self.assertEqual(got['used'], [])
        self.assertEqual(got['unreached'], [{'name': 'Web', 'reason': 'private'}])
        self.assertNotIn('calls', got)


if __name__ == '__main__':
    unittest.main()


class TheModelIsToldTheDataMaySpan(unittest.TestCase):
    """e2e C4: the answer needed billing (SQL) and orders (MongoDB); every run read part."""

    DBS = 'DATABASES you can query, by name: billing, accounts. Read-only.'

    def test_a_source_beside_a_database_says_to_combine_them(self):
        from llm_core.sources.facts import brief

        orders = [{'name': 'orders', 'engine': 'MongoDB'}]
        self.assertIn('THE DATA MAY BE SPLIT', brief(orders, [], databases=self.DBS))

    def test_two_databases_alone_say_it_too(self):
        from llm_core.sources.facts import brief

        self.assertIn('THE DATA MAY BE SPLIT', brief([], [], databases=self.DBS))

    def test_one_place_says_nothing(self):
        from llm_core.sources.facts import brief

        one = 'DATABASES you can query, by name: billing. Read-only.'
        self.assertNotIn('SPLIT', brief([], [], databases=one))
        self.assertNotIn('SPLIT', brief([{'name': 'logs'}], []))

    def test_github_or_another_server_beside_one_database_says_nothing(self):
        from llm_core.sources.facts import brief

        one = 'DATABASES you can query, by name: billing. Read-only.'
        servers = [{'name': 'GitHub', 'engine': ''}, {'name': 'Sentry', 'engine': ''}]
        self.assertNotIn('SPLIT', brief(servers, [], databases=one))
        mongo = [{'name': 'GitHub', 'engine': ''}, {'name': 'orders', 'engine': 'MongoDB'}]
        self.assertNotIn('SPLIT', brief(mongo, []))
        self.assertIn('SPLIT', brief(mongo, [], databases=one))


class AHostedDatabaseIsNamedAsADatabase(unittest.TestCase):
    """e2e C4: MongoDB sat among the SOURCES while the SQL ones had a DATABASES line, and
    Haiku read only the SQL ones."""

    def test_its_engine_puts_it_on_a_databases_line(self):
        from llm_core.sources.facts import brief

        told = brief([{'name': 'orders', 'engine': 'MongoDB'}, {'name': 'logs'}], [])
        self.assertIn('DATABASES reached as sources, by name: orders (MongoDB).', told)
        self.assertNotIn('logs (', told)

    def test_a_server_with_no_engine_adds_no_line(self):
        from llm_core.sources.facts import brief

        self.assertNotIn('DATABASES', brief([{'name': 'logs', 'engine': ''}], []))

    def test_the_runtime_offers_each_server_with_its_engine(self):
        runtime = _runtime([_Session('logs', [_spec('search')])])
        self.assertEqual(runtime.offered(), [{'name': 'logs', 'engine': ''}])
