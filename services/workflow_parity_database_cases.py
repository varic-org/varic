"""Parity cases for the DATABASE nodes: `query` and `dest` run on both planes.

Split out of workflow_parity_cases.py like its siblings; assembled back into `CASES`
there, which is the only name either runner imports. Each runner hands its plane's
executor the same resolver (`workflow_parity_kit.database_resolver`): the real backend over
the real engine files with only the DRIVERS faked, so what these cases compare is the
executor a plane wires and the engine it dispatches to — its outputs, its trace event, and
the sentence it fails by — never the wire. Connection '1' is Postgres, '2' is MySQL
(R385: both engines, both planes), '3' names an engine no file serves.

`integrations.database.nodes` is the shared executor both planes wrap, so its sentences are
the spec's wire text and are imported rather than copied.
"""

from workflow_parity_kit import (
    DATABASE_ROWS,
    MYSQL_ROWS,
    UNKNOWN_ENGINE,
    Case,
    _want,
    _want_status,
    edge,
    node,
)

from integrations.database import engine_for, engine_ids
from integrations.database.base import unsupported_engine
from integrations.database.nodes import NO_CONNECTION, NO_SQL


def _check_query_rows(rows):
    def check(outputs, status):
        _want_status(status, 'done', 'a query step naming a connection the plane serves must RUN')
        _want(
            outputs.get('q'),
            {'rows': rows, 'count': len(rows)},
            "a query step's rows and their count reach its outputs — the engine file's own",
        )
        _want(
            (outputs.get('out') or {}).get('got'),
            {'rows': rows, 'count': len(rows)},
            'the whole output flows downstream — a step bound to it sees `rows` and `count`',
        )

    return check


def _nodes_query_rows(rows):
    def check(nodes):
        events = [e for e in (nodes.get('q') or {}).get('trace') or [] if e.get('kind') == 'query']
        if len(events) != 1:
            raise AssertionError(
                f'a query step must report EXACTLY ONE `query` trace event — found {len(events)}'
            )
        _want(events[0].get('rows'), len(rows), 'the event carries the row count')
        _want(events[0].get('read_only'), True, 'read-only is the default and the event says so')

    return check


def _query(connection, query='select id, name from things'):
    return node(
        'q',
        'query',
        integration='database',
        capability='query',
        connection=connection,
        query=query,
        read_only='true',
    )


def _check_failed(outputs, status):
    _want_status(status, 'failed', 'a database step that cannot do its job must FAIL the run')


def _nodes_refused_by(sentence, node_id):
    def check(nodes):
        step = nodes.get(node_id) or {}
        _want(step.get('status'), 'failed', 'the step itself is failed — never done, never skipped')
        _want(
            step.get('error'),
            sentence,
            'both planes refuse by the SAME sentence (the shared executor wrote it)',
        )
        _want(
            ((step.get('outputs') or {}).get('error') or {}).get('kind'),
            'infra',
            'the refusal carries the infra kind so the run panel badges it',
        )
        if any(e.get('kind') == 'skipped' for e in step.get('trace') or []):
            raise AssertionError('a refused database step must not say `skipped`')

    return check


def _check_dest_rowcount(rows):
    def check(outputs, status):
        _want_status(status, 'done', 'a write step naming a connection the plane serves must RUN')
        _want(
            outputs.get('d'),
            {'written': True, 'rowcount': len(rows)},
            'a write step reports that it wrote and how many rows',
        )

    return check


def _nodes_dest_rowcount(rows):
    def check(nodes):
        events = [e for e in (nodes.get('d') or {}).get('trace') or [] if e.get('kind') == 'dest']
        if len(events) != 1:
            raise AssertionError(
                f'a write step must report EXACTLY ONE `dest` trace event — found {len(events)}'
            )
        _want(events[0].get('rowcount'), len(rows), 'the event carries the rowcount')

    return check


DATABASE_CASES = [
    Case(
        name='a query step returns its rows on both planes',
        nodes=[_query('1'), node('out', 'echo', input='{{ q }}')],
        edges=[edge('q', 'out')],
        check=_check_query_rows(DATABASE_ROWS),
        check_nodes=_nodes_query_rows(DATABASE_ROWS),
    ),
    Case(
        name='a query step on a MySQL connection runs the MySQL engine on both planes',
        nodes=[_query('2'), node('out', 'echo', input='{{ q }}')],
        edges=[edge('q', 'out')],
        check=_check_query_rows(MYSQL_ROWS),
        check_nodes=_nodes_query_rows(MYSQL_ROWS),
    ),
    Case(
        name='a query step on an engine no file serves fails on both planes by the same sentence',
        nodes=[_query('3'), node('out', 'echo', input='{{ q.rows }}')],
        edges=[edge('q', 'out')],
        check=_check_failed,
        check_nodes=_nodes_refused_by(
            unsupported_engine(UNKNOWN_ENGINE, [engine_for(i).name for i in engine_ids()]), 'q'
        ),
    ),
    Case(
        name='a query step with no connection fails on both planes by the same sentence',
        nodes=[
            node(
                'q',
                'query',
                integration='database',
                capability='query',
                connection='',
                query='select 1',
            ),
            node('out', 'echo', input='{{ q.rows }}'),
        ],
        edges=[edge('q', 'out')],
        check=_check_failed,
        check_nodes=_nodes_refused_by(NO_CONNECTION, 'q'),
    ),
    Case(
        name='a write step commits and reports its rowcount on both planes',
        nodes=[
            node(
                'd',
                'dest',
                integration='database',
                capability='write',
                connection='1',
                sql="update things set name = 'x'",
            ),
        ],
        edges=[],
        check=_check_dest_rowcount(DATABASE_ROWS),
        check_nodes=_nodes_dest_rowcount(DATABASE_ROWS),
    ),
    Case(
        name='a write step on a MySQL connection commits through the MySQL engine on both planes',
        nodes=[
            node(
                'd',
                'dest',
                integration='database',
                capability='write',
                connection='2',
                sql="update things set name = 'x'",
            ),
        ],
        edges=[],
        check=_check_dest_rowcount(MYSQL_ROWS),
        check_nodes=_nodes_dest_rowcount(MYSQL_ROWS),
    ),
    Case(
        name='a write step with no statement fails on both planes instead of passing green',
        nodes=[
            node('d', 'dest', integration='database', capability='write', connection='1', sql=''),
        ],
        edges=[],
        check=_check_failed,
        check_nodes=_nodes_refused_by(NO_SQL, 'd'),
    ),
]
