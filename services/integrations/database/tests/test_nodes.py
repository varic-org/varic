"""The shared `query` / `dest` executors: what a database node does, on any plane.

Run from services/:
    python -m unittest integrations.database.tests.test_nodes -v

Both planes wrap these two classes in a three-line adapter (a resolver closure and the
plane's NodeFailure), so what is pinned here is the whole behaviour of a database node:
the outputs, the one trace event, and every refusal — a node that cannot do its job FAILS,
by sentence, and never emits `skipped` with its input passed through (R12, R129).
"""

import unittest

from integrations.database import errors, live, nodes

ROWS = [{'id': 1, 'name': 'a'}, {'id': 2, 'name': 'b'}]
SCRUB_WORDS = (
    'oauth',
    'token',
    'sk-ant',
    'authorization',
    'bearer',
    'credential',
    'api_key',
    'apikey',
    '.enc',
    'secret',
    'password',
    'passwd',
)


class _Fail(Exception):
    """Stands in for a plane's NodeFailure(kind='infra')."""


def _fail(message):
    return _Fail(message)


class _Backend:
    def __init__(self, rows=ROWS, boom=None, enforces=None):
        self.rows = rows
        self.boom = boom
        self.enforces = enforces  # what `fetch` reports it RAN as; None = as asked
        self.calls = []

    def fetch(self, query, read_only=True, limit=500, timeout_s=60):
        self.calls.append(('fetch', query, read_only, timeout_s))
        if self.boom:
            raise self.boom
        ran = read_only if self.enforces is None else self.enforces
        return {'rows': [dict(r) for r in self.rows], 'read_only': ran}

    def run_write(self, sql, timeout_s=300):
        self.calls.append(('write', sql, timeout_s))
        if self.boom:
            raise self.boom
        return {'rowcount': 2}


class _Resolver:
    def __init__(self, backend=None, boom=None):
        self.backend = backend or _Backend()
        self.boom = boom
        self.asked = []

    def __call__(self, cid):
        self.asked.append(cid)
        if self.boom:
            raise self.boom
        return self.backend


class _Ctx:
    def __init__(self, node_type, **cfg):
        self.node_id = 'db'
        self.node_type = node_type
        self.config = cfg
        self.trace = []

    def emit(self, event):
        self.trace.append(dict(event))


def _query(resolver=None, **cfg):
    resolver = resolver or _Resolver()
    cfg = {'integration': 'database', 'connection': '1', 'query': 'select 1', **cfg}
    return nodes.QueryExec(resolver, _fail), _Ctx('query', **cfg), resolver


def _dest(resolver=None, **cfg):
    resolver = resolver or _Resolver()
    cfg = {'integration': 'database', 'connection': '1', 'sql': 'update t set x = 1', **cfg}
    return nodes.DestExec(resolver, _fail), _Ctx('dest', **cfg), resolver


class QueryNode(unittest.TestCase):
    def test_returns_the_rows_and_their_count_and_says_so_once(self):
        step, ctx, resolver = _query()
        self.assertEqual(step.run(ctx), {'rows': ROWS, 'count': 2})
        self.assertEqual(ctx.trace, [{'kind': 'query', 'rows': 2, 'read_only': True}])
        self.assertEqual(resolver.asked, ['1'])
        self.assertEqual(resolver.backend.calls, [('fetch', 'select 1', True, 60)])

    def test_read_only_is_the_default_and_the_string_false_opts_out(self):
        step, ctx, resolver = _query(read_only='false')
        step.run(ctx)
        self.assertEqual(resolver.backend.calls, [('fetch', 'select 1', False, 60)])
        self.assertEqual(ctx.trace[0]['read_only'], False)

    def test_the_trace_reports_the_mode_the_backend_ran_not_the_one_asked(self):
        # A backend that could not enforce read-only says so, and the event carries THAT —
        # an event that echoed the request would read "read-only" over a write path.
        step, ctx, _r = _query(resolver=_Resolver(_Backend(enforces=False)), read_only='true')
        step.run(ctx)
        self.assertEqual(ctx.trace[0]['read_only'], False)

    def test_a_statement_timeout_on_the_step_reaches_the_backend_in_seconds(self):
        step, ctx, resolver = _query(statement_timeout='5')
        step.run(ctx)
        self.assertEqual(resolver.backend.calls[0][3], 5)

    def test_a_blank_or_bad_timeout_falls_back_to_the_default(self):
        for value in ('', 'soon', '0', '-3', None):
            with self.subTest(value=value):
                step, ctx, resolver = _query(statement_timeout=value)
                step.run(ctx)
                self.assertEqual(resolver.backend.calls[0][3], 60)

    def test_no_connection_selected_fails_without_asking_the_resolver(self):
        for cid in ('', None):
            with self.subTest(connection=cid):
                step, ctx, resolver = _query(connection=cid)
                with self.assertRaises(_Fail) as raised:
                    step.run(ctx)
                self.assertEqual(str(raised.exception), nodes.NO_CONNECTION)
                self.assertEqual(resolver.asked, [])
                self.assertEqual(ctx.trace, [])

    def test_a_resolver_refusal_becomes_the_nodes_failure_verbatim(self):
        step, ctx, _r = _query(resolver=_Resolver(boom=errors.DatabaseError(nodes.MISSING_OR_OFF)))
        with self.assertRaises(_Fail) as raised:
            step.run(ctx)
        self.assertEqual(str(raised.exception), nodes.MISSING_OR_OFF)

    def test_a_backend_refusal_becomes_the_nodes_failure_verbatim(self):
        backend = _Backend(boom=errors.DatabaseError(live.NO_HOST))
        step, ctx, _r = _query(resolver=_Resolver(backend))
        with self.assertRaises(_Fail) as raised:
            step.run(ctx)
        self.assertEqual(str(raised.exception), live.NO_HOST)

    def test_an_unexpected_backend_error_names_only_its_type(self):
        # The backend owns every sentence (it classifies the driver's errors); anything else
        # that escapes it is not passed through — a raw line may carry a host or a user.
        backend = _Backend(boom=RuntimeError('FATAL:  database "app" does not exist\nDETAIL: x'))
        step, ctx, _r = _query(resolver=_Resolver(backend))
        with self.assertRaises(_Fail) as raised:
            step.run(ctx)
        self.assertEqual(str(raised.exception), 'database error: RuntimeError')

    def test_the_failure_is_whatever_the_plane_handed_in(self):
        class _Mine(Exception):
            pass

        step = nodes.QueryExec(_Resolver(), lambda m: _Mine(m))
        with self.assertRaises(_Mine):
            step.run(_Ctx('query', integration='database', connection='', query='select 1'))


class DestNode(unittest.TestCase):
    def test_commits_and_reports_the_rowcount_and_says_so_once(self):
        step, ctx, resolver = _dest()
        self.assertEqual(step.run(ctx), {'written': True, 'rowcount': 2})
        self.assertEqual(ctx.trace, [{'kind': 'dest', 'rowcount': 2}])
        self.assertEqual(resolver.backend.calls, [('write', 'update t set x = 1', 300)])

    def test_a_statement_timeout_on_the_step_reaches_the_write(self):
        step, ctx, resolver = _dest(statement_timeout='30')
        step.run(ctx)
        self.assertEqual(resolver.backend.calls[0][2], 30)

    def test_no_connection_selected_fails(self):
        step, ctx, resolver = _dest(connection='')
        with self.assertRaises(_Fail) as raised:
            step.run(ctx)
        self.assertEqual(str(raised.exception), nodes.NO_CONNECTION)
        self.assertEqual(resolver.asked, [])

    def test_no_statement_fails_before_the_connection_is_opened(self):
        for sql in ('', '   ', None):
            with self.subTest(sql=sql):
                step, ctx, resolver = _dest(sql=sql)
                with self.assertRaises(_Fail) as raised:
                    step.run(ctx)
                self.assertEqual(str(raised.exception), nodes.NO_SQL)
                self.assertEqual(resolver.asked, [])
                self.assertEqual(ctx.trace, [])

    def test_a_write_to_anything_but_a_database_fails_instead_of_passing_through(self):
        step, ctx, resolver = _dest(integration='github', input={'x': 1})
        with self.assertRaises(_Fail) as raised:
            step.run(ctx)
        self.assertIn("'github'", str(raised.exception))
        self.assertIn("'database'", str(raised.exception))
        self.assertEqual(resolver.asked, [])
        self.assertEqual(ctx.trace, [])

    def test_a_backend_refusal_fails_the_write_verbatim(self):
        backend = _Backend(
            boom=errors.DatabaseError('database error: permission denied for table t')
        )
        step, ctx, _r = _dest(resolver=_Resolver(backend))
        with self.assertRaises(_Fail) as raised:
            step.run(ctx)
        self.assertEqual(str(raised.exception), 'database error: permission denied for table t')


class Sentences(unittest.TestCase):
    def test_no_refusal_contains_a_word_the_scrubber_blanks(self):
        # llm_core's `sanitize_error` replaces any message carrying one of these words with
        # 'AI service error (...)' — a refusal the user never reads is a refusal that
        # explains nothing.
        for sentence in nodes.SENTENCES + live.SENTENCES:
            lowered = sentence.lower()
            for word in SCRUB_WORDS:
                self.assertNotIn(word, lowered, sentence)


if __name__ == '__main__':
    unittest.main()
