"""The sources runtime: three ceilings, drop-alone, composite routing, the report (§2, §4).

Run from services/:
    python -m unittest llm_core.sources.tests.test_runtime -v

Hermetic: sessions are fakes with the `SyncSession` surface (`tools()` / `call()` /
`close()`), so nothing here dials. What is pinned is the HONESTY machinery the invariants
demand — every ceiling reported exactly once, a dead server dropped alone with its reason
while the others keep answering, every call named in the report — on a runtime that knows
no vendor and no plane.
"""

import threading
import time
import unittest

from ..mcp_sdk import SourceDown, SourceTimeout
from ..runtime import (
    DEFAULT_CALL_CAP,
    DEFAULT_CALL_TIMEOUT,
    DEFAULT_MINUTE_CAP,
    Budget,
    Composite,
    Server,
    SourcesRuntime,
    caps,
)


class _Emit:
    def __init__(self):
        self.events = []

    def __call__(self, event):
        self.events.append(event)

    def kinds(self):
        return [e['kind'] for e in self.events]

    def of(self, kind):
        return [e for e in self.events if e['kind'] == kind]


class _Session:
    """A dialled server with the SyncSession surface."""

    def __init__(self, name, tools=('search',), fail=None):
        self.name = name
        self._tools = [
            {'name': t, 'description': '', 'input_schema': {'type': 'object'}} for t in tools
        ]
        self.fail = fail  # an exception instance to raise on every call, or None
        self.calls = []
        self.closed = False

    def open(self):
        if isinstance(self.fail, SourceDown):
            raise self.fail

    def tools(self):
        return list(self._tools)

    def call(self, name, args, timeout):
        self.calls.append((name, args, timeout))
        if self.fail is not None:
            raise self.fail
        return f'{self.name}:{name}:{args.get("q", "")}', False

    def close(self):
        self.closed = True


def _runtime(*sessions, call_cap=60, seconds_cap=600, timeout=30, now=None, emit=None):
    clock = now or (lambda: 0.0)
    servers = [Server(s.name, s, s.tools()) for s in sessions]
    return SourcesRuntime(
        servers, Budget(call_cap, seconds_cap, now=clock), timeout, emit or _Emit()
    )


class TheCapKeys(unittest.TestCase):
    def test_the_defaults_are_the_defaults(self):
        self.assertEqual(caps({}), (60, 600, 30))
        self.assertEqual((DEFAULT_CALL_CAP, DEFAULT_MINUTE_CAP, DEFAULT_CALL_TIMEOUT), (60, 10, 30))

    def test_a_node_may_raise_or_lower_any_of_the_three(self):
        cfg = {'sources_call_cap': 5, 'sources_minute_cap': 2, 'sources_call_timeout': '7'}
        self.assertEqual(caps(cfg), (5, 120, 7))

    def test_a_garbage_cap_falls_back_rather_than_meaning_no_cap(self):
        for raw in ('', 'lots', None, 0, -3):
            self.assertEqual(caps({'sources_call_cap': raw})[0], 60, raw)


class TheBudget(unittest.TestCase):
    def test_counting_happens_when_WE_make_the_call(self):
        b = Budget(3, 600, now=lambda: 0.0)
        b.record('logs', 'search')
        self.assertEqual(b.calls, 1)
        self.assertFalse(b.exceeded())
        b.record('logs', 'search')
        b.record('sentry', 'get_event')
        self.assertIn('3-call', b.exceeded())

    def test_the_clock_is_a_ceiling_too(self):
        clock = [0.0]
        b = Budget(60, 120, now=lambda: clock[0])
        self.assertFalse(b.exceeded())
        clock[0] = 121.0
        self.assertIn('minutes', b.exceeded())
        self.assertEqual(b.ceiling()[0], 'minutes')


class TheReport(unittest.TestCase):
    def test_every_call_is_named_and_the_raw_count_kept(self):
        """R327. Deduped for reading, but `calls` keeps the truth — "it called
        search_issues eleven times" is visible in the count, not hidden behind one line."""
        b = Budget(60, 600, now=lambda: 0.0)
        for _ in range(3):
            b.record('sentry', 'search_issues')
        b.record('logs', 'search_logs')
        report = b.report()
        self.assertEqual(report['calls'], 4)
        self.assertEqual(report['tools'], ['sentry · search_issues', 'logs · search_logs'])

    def test_the_runtime_report_is_the_budgets(self):
        emit = _Emit()
        rt = _runtime(_Session('sentry', ('search',)), emit=emit)
        rt.call('sentry__search', {'q': 'x'})
        rt.call('sentry__search', {'q': 'y'})
        self.assertEqual(rt.report()['calls'], 2)
        self.assertEqual(rt.report()['tools'], ['sentry · search'])

    def test_every_call_emits_a_tool_row_naming_its_source(self):
        emit = _Emit()
        rt = _runtime(_Session('sentry', ('search',)), emit=emit)
        text, is_error = rt.call('sentry__search', {'q': 'x'})
        self.assertEqual((text, is_error), ('sentry:search:x', False))
        row = emit.of('tool')[0]
        self.assertEqual(row['tool'], 'sentry__search')
        self.assertEqual(row['source'], 'sentry')
        self.assertEqual(row['chars'], len(text))


class TheThreeCeilings(unittest.TestCase):
    def test_a_ceiling_withdraws_the_sources_and_says_so_once(self):
        """R328. The cap really stops the next call: the tools leave the offer, the event
        fires exactly once, and a call the model still makes gets the cap sentence."""
        emit = _Emit()
        rt = _runtime(_Session('logs'), call_cap=2, emit=emit)
        rt.call('logs__search', {})
        rt.call('logs__search', {})
        self.assertEqual(rt.tools(), [])
        text, is_error = rt.call('logs__search', {})
        self.assertTrue(is_error)
        self.assertIn('2-call', text)
        rt.call('logs__search', {})
        rt.tools()
        capped = emit.of('sources_capped')
        self.assertEqual(len(capped), 1)
        self.assertEqual(capped[0]['ceiling'], 'calls')
        self.assertEqual((capped[0]['calls'], capped[0]['cap']), (2, 2))
        self.assertEqual(rt.report()['calls'], 2)  # the refused calls were never made

    def test_the_wall_clock_bites_before_a_call_and_at_the_top_of_a_turn(self):
        clock = [0.0]
        emit = _Emit()
        rt = _runtime(_Session('logs'), seconds_cap=60, now=lambda: clock[0], emit=emit)
        self.assertEqual(len(rt.tools()), 1)
        clock[0] = 61.0
        self.assertEqual(rt.tools(), [])  # top of the turn
        capped = emit.of('sources_capped')
        self.assertEqual(capped[0]['ceiling'], 'minutes')
        self.assertEqual((capped[0]['seconds'], capped[0]['cap']), (61, 1))

    def test_a_timed_out_call_is_reported_counted_and_the_third_in_a_row_drops_the_server(self):
        emit = _Emit()
        slow = _Session('slow', fail=SourceTimeout(30))
        rt = _runtime(slow, _Session('fast'), timeout=30, emit=emit)
        for _ in range(2):
            text, is_error = rt.call('slow__search', {})
            self.assertTrue(is_error)
            self.assertIn('timed out after 30s', text)
        self.assertEqual(len(rt.tools()), 2)
        rt.call('slow__search', {})
        self.assertEqual([t['name'] for t in rt.tools()], ['fast__search'])
        self.assertEqual(rt.report()['calls'], 3)  # a timeout still counts toward the cap
        self.assertEqual(emit.of('tool')[0]['error'], 'timed out after 30s')
        lost = emit.of('sources_unreachable')
        self.assertEqual(len(lost), 1)
        self.assertEqual(lost[0]['names'], ['slow'])
        self.assertIn('3 calls in a row', rt.unreached()[0]['reason'])

    def test_a_successful_call_resets_the_consecutive_count(self):
        emit = _Emit()
        s = _Session('flaky', fail=SourceTimeout(1))
        rt = _runtime(s, timeout=1, emit=emit)
        rt.call('flaky__search', {})
        rt.call('flaky__search', {})
        s.fail = None
        rt.call('flaky__search', {})
        s.fail = SourceTimeout(1)
        rt.call('flaky__search', {})
        self.assertEqual(emit.of('sources_unreachable'), [])


class ADeadServer(unittest.TestCase):
    def test_is_dropped_alone_and_the_others_answer(self):
        """R337. A vendor's outage is not varic's outage: the dead one joins `unreached()`
        with its reason, its tools leave the offer, and the live one keeps answering."""
        emit = _Emit()
        dead = _Session('dead', fail=SourceDown('could not be reached (connection closed)'))
        rt = _runtime(dead, _Session('live'), emit=emit)
        text, is_error = rt.call('dead__search', {'q': 'x'})
        self.assertTrue(is_error)
        self.assertIn('dead could not be reached', text)
        self.assertEqual([t['name'] for t in rt.tools()], ['live__search'])
        self.assertFalse(rt.has('dead__search'))
        self.assertEqual(rt.call('live__search', {'q': 'y'}), ('live:search:y', False))
        self.assertEqual(
            rt.unreached(),
            [{'name': 'dead', 'reason': 'could not be reached (connection closed)'}],
        )
        lost = emit.of('sources_unreachable')[0]
        self.assertEqual(lost['names'], ['dead'])
        self.assertIn('connection closed', lost['note'])
        self.assertTrue(dead.closed)


class CallNeverRaises(unittest.TestCase):
    def test_close_during_an_in_flight_call_returns_an_error_sentence(self):
        """`close()` empties the server list under the call's feet; the drop that follows
        must be a no-op, not a ValueError out of `_servers.remove`."""
        gate = threading.Event()

        class _Blocking(_Session):
            def call(self, name, args, timeout):
                gate.wait(5)
                raise SourceDown('closed')

            def close(self):
                self.closed = True
                gate.set()

        emit = _Emit()
        rt = _runtime(_Blocking('s'), emit=emit)
        out = {}
        worker = threading.Thread(target=lambda: out.setdefault('got', rt.call('s__search', {})))
        worker.start()
        time.sleep(0.05)
        rt.close()
        worker.join(5)
        self.assertFalse(worker.is_alive())
        self.assertEqual(out['got'][1], True)
        self.assertIn('closed', out['got'][0])
        self.assertEqual(rt.unreached(), [])  # drop-after-close is a no-op

    def test_two_threads_failing_one_server_both_get_sentences(self):
        barrier = threading.Barrier(2, timeout=5)

        class _Failing(_Session):
            def call(self, name, args, timeout):
                barrier.wait()
                raise SourceDown('could not be reached (connection closed)')

        emit = _Emit()
        rt = _runtime(_Failing('s'), emit=emit)
        results, errors = [], []

        def go():
            try:
                results.append(rt.call('s__search', {}))
            except Exception as exc:  # noqa: BLE001 — the point of the test
                errors.append(exc)

        threads = [threading.Thread(target=go) for _ in range(2)]
        for t in threads:
            t.start()
        for t in threads:
            t.join(5)
        self.assertEqual(errors, [])
        self.assertEqual([r[1] for r in results], [True, True])
        self.assertEqual(len(rt.unreached()), 1)
        self.assertEqual(len(emit.of('sources_unreachable')), 1)


class AfterClose(unittest.TestCase):
    def test_capped_and_tools_are_quiet(self):
        emit = _Emit()
        rt = _runtime(_Session('logs'), call_cap=1, emit=emit)
        rt.call('logs__search', {})
        rt.close()
        before = len(emit.events)
        self.assertEqual(rt.tools(), [])
        rt.capped()
        self.assertEqual(rt.call('logs__search', {})[1], True)
        self.assertEqual(len(emit.events), before)


class TheWithdrawnDoor(unittest.TestCase):
    """Once a ceiling fires, every refused call is still ON THE RECORD."""

    def test_a_call_past_the_cap_is_refused_with_a_tool_row_saying_withdrawn(self):
        emit = _Emit()
        rt = _runtime(_Session('a'), call_cap=1, emit=emit)
        rt.call('a__search', {})
        text, is_error = rt.call('a__search', {})
        self.assertTrue(is_error)
        self.assertIn('1-call', text)
        rows = emit.of('tool')
        self.assertEqual(len(rows), 2)
        self.assertEqual((rows[1]['tool'], rows[1]['error']), ('a__search', 'withdrawn'))
        self.assertEqual(rows[1]['source'], 'a')

    def test_withdrawn_is_the_hooks_question_and_says_nothing_before_the_cap(self):
        emit = _Emit()
        rt = _runtime(_Session('a'), call_cap=1, emit=emit)
        self.assertEqual(rt.withdrawn('a__search'), '')
        self.assertEqual(emit.of('tool'), [])
        rt.call('a__search', {})
        self.assertIn('withdrawn', rt.withdrawn('a__search'))
        self.assertEqual(emit.of('tool')[-1]['error'], 'withdrawn')

    def test_one_tool_can_be_withdrawn_alone_and_its_server_stays(self):
        emit = _Emit()
        rt = _runtime(_Session('a', tools=('search', 'hostile')), emit=emit)
        rt.withdraw('a__hostile', 'Gemini rejected its schema: $schema')
        self.assertEqual([t['name'] for t in rt.tools()], ['a__search'])
        self.assertEqual(rt.names(), ['a'])
        self.assertFalse(rt.has('a__hostile'))
        lost = emit.of('tools_withdrawn')
        self.assertEqual(len(lost), 1)
        self.assertEqual(lost[0]['tools'], ['a__hostile'])
        self.assertIn('rejected its schema', lost[0]['note'])


class TheSecondsAreBusyTime(unittest.TestCase):
    def test_report_seconds_is_time_inside_source_calls_not_the_steps_wall_clock(self):
        """A step whose one source call took a fraction of a second must not report the
        model's thinking as source cost; the minute ceiling still reads the wall clock."""

        class _Slow(_Session):
            def call(self, name, args, timeout):
                time.sleep(0.3)
                return 'ok', False

        clock = [1000.0]
        budget = Budget(60, 600, now=lambda: clock[0])
        slow = _Slow('a')
        rt = SourcesRuntime([Server(slow.name, slow, slow.tools())], budget, 5, _Emit())
        rt.call('a__search', {})
        clock[0] += 100  # the model thought for a hundred seconds
        self.assertAlmostEqual(rt.report()['seconds'], 0.3, delta=0.15)
        self.assertGreaterEqual(budget.elapsed(), 100)


class _Catalog:
    def __init__(self):
        self.calls = []

    def schemas(self):
        return [{'name': 'read_file', 'description': '', 'input_schema': {'type': 'object'}}]

    def call(self, name, args):
        self.calls.append((name, args))
        return f'catalog:{name}', False

    def withdraw(self, name):
        self.withdrawn = name
        self.schemas = list


class TheComposite(unittest.TestCase):
    def test_it_routes_by_membership_never_by_name_shape(self):
        emit = _Emit()
        catalog = _Catalog()
        sources = _runtime(_Session('logs'), emit=emit)
        c = Composite(catalog, sources, emit)
        self.assertEqual([t['name'] for t in c.schemas()], ['read_file', 'logs__search'])
        self.assertEqual(c.call('logs__search', {'q': 'x'}), ('logs:search:x', False))
        self.assertEqual(c.call('read_file', {'path': 'p'}), ('catalog:read_file', False))
        self.assertEqual(c.step_calls, 1)  # the catalog tally, and only the catalog

    def test_the_catalog_cap_withdraws_the_catalog_and_leaves_the_sources(self):
        """A capped reader can still ask its sources; the two families are separate."""
        emit = _Emit()
        c = Composite(_Catalog(), _runtime(_Session('logs'), emit=emit), emit, catalog_cap=1)
        c.call('read_file', {})
        self.assertEqual([t['name'] for t in c.schemas()], ['logs__search'])
        c.schemas()
        self.assertEqual(len(emit.of('tools_capped')), 1)
        capped = emit.of('tools_capped')[0]
        self.assertEqual((capped['ran'], capped['cap']), (1, 1))
        self.assertIn('1-call tool budget', capped['note'], 'the cloud row carries a note too')
        self.assertFalse(c.exhausted)

    def test_both_families_withdrawn_is_exhausted(self):
        emit = _Emit()
        c = Composite(
            _Catalog(), _runtime(_Session('logs'), call_cap=1, emit=emit), emit, catalog_cap=1
        )
        c.call('read_file', {})
        c.call('logs__search', {})
        self.assertEqual(c.schemas(), [])
        self.assertTrue(c.exhausted)

    def test_a_catalog_call_past_the_cap_is_refused_counted_and_a_tool_row(self):
        """The cap is a CAP, not an offer: a model that still names a catalog tool after
        it was withdrawn gets the refusal as its result, the call never reaches the
        catalog body, and the run shows one `tool` row with `error: 'withdrawn'` — the
        same shape `SourcesRuntime.withdrawn` gives a refused source call."""
        emit = _Emit()
        catalog = _Catalog()
        c = Composite(catalog, _runtime(_Session('logs'), emit=emit), emit, catalog_cap=1)
        c.call('read_file', {'path': 'a'})
        text, is_error = c.call('read_file', {'path': 'b'})
        self.assertTrue(is_error)
        self.assertIn('withdrawn', text)
        self.assertEqual(catalog.calls, [('read_file', {'path': 'a'})], 'the 2nd never ran')
        self.assertEqual(c.step_calls, 2, 'a refused call is still counted')
        rows = [e for e in emit.of('tool') if e.get('error') == 'withdrawn']
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]['tool'], 'read_file')
        self.assertIn('1-call tool budget', rows[0]['note'])
        self.assertEqual(len(emit.of('tools_capped')), 1)

    def test_an_unknown_name_with_no_catalog_is_still_counted(self):
        """The docstring's parity claim: every call routed to the catalog family counts,
        refused names included, whether or not a catalog exists to refuse it."""
        c = Composite(None, _runtime(_Session('logs'), emit=_Emit()), _Emit())
        text, is_error = c.call('nope', {})
        self.assertTrue(is_error)
        self.assertEqual(c.step_calls, 1)

    def test_a_vendors_refusal_of_a_catalog_tool_leaves_the_offer_and_is_reported_once(self):
        emit = _Emit()
        c = Composite(_Catalog(), None, emit)
        c.withdraw('read_file', 'refused by the vendor')
        self.assertEqual(c.schemas(), [])
        self.assertEqual(len(emit.of('tools_withdrawn')), 1)
        self.assertEqual(emit.of('tools_withdrawn')[0]['tools'], ['read_file'])

    def test_a_step_with_no_sources_is_the_catalog_alone(self):
        """An unknown name falls to the catalog, which is the authority on refusing it —
        the composite never parses a name to decide."""
        catalog = _Catalog()
        c = Composite(catalog, None, _Emit())
        self.assertEqual([t['name'] for t in c.schemas()], ['read_file'])
        c.call('logs__search', {})
        self.assertEqual(catalog.calls, [('logs__search', {})])


if __name__ == '__main__':
    unittest.main()
