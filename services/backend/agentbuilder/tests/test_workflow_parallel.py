"""Independent steps run at the same time, on this plane too (R174).

Cloud mirror of orchestrator/tests/test_workflow_parallel.py. What is asserted is OVERLAP,
not elapsed time — a wall-clock assertion is a flake on a loaded machine and proves nothing
about the mechanism, while recording when each step entered and left cannot pass serially.

`TransactionTestCase`, deliberately: a plain `TestCase` wraps the test in a transaction that
a WORKER THREAD's connection cannot see, so a step reading its own rows from a wave would
find an empty database. That is exactly why `parallel` is opt-in rather than ambient.
"""

import threading
import time
import unittest

from django.contrib.auth import get_user_model
from django.test import TransactionTestCase

from devtools.models import Project

from ..workflow.executor import MAX_PARALLEL_STEPS, run_workflow


class _Slow:
    def __init__(self, seconds=0.25):
        self.seconds, self.spans, self.threads = seconds, {}, {}
        self._lock = threading.Lock()

    def run(self, ctx):
        start = time.monotonic()
        time.sleep(self.seconds)
        with self._lock:
            self.spans[ctx.node_id] = (start, time.monotonic())
            self.threads[ctx.node_id] = threading.get_ident()
        return {'value': ctx.node_id}


class _Trigger:
    def run(self, ctx):
        return dict(ctx.config.get('_payload') or {})


def _overlap(a, b):
    return min(a[1], b[1]) - max(a[0], b[0])


class ParallelStepsTests(TransactionTestCase):
    def setUp(self):
        self.user = get_user_model().objects.create_user(username='dev', password='pw')
        self.project = Project.objects.create(name='varic', owner=self.user, github_repo='o/r')
        self.slow = _Slow()

    def _fan(self, n=3):
        nodes = [{'id': 'start', 'type': 'trigger', 'config': {'cfg': {}, '_payload': {}}}]
        edges = []
        for i in range(n):
            nodes.append({'id': f'b{i}', 'type': 'work', 'config': {'cfg': {}}})
            edges.append({'source': 'start', 'target': f'b{i}'})
        return nodes, edges

    def _run(self, n=3, parallel=True):
        nodes, edges = self._fan(n)
        return run_workflow(
            owner=self.user,
            project=self.project,
            nodes=nodes,
            edges=edges,
            node_registry={'trigger': _Trigger(), 'work': self.slow},
            trigger_payload={},
            parallel=parallel,
        )

    def test_three_independent_branches_overlap(self):
        self._run(3)
        spans = [self.slow.spans[f'b{i}'] for i in range(3)]
        for i in range(3):
            for j in range(i + 1, 3):
                self.assertGreater(
                    _overlap(spans[i], spans[j]),
                    0,
                    f'b{i} and b{j} did not overlap — the fan-out ran serially',
                )

    def test_they_really_are_different_threads(self):
        self._run(3)
        self.assertEqual(
            len(set(self.slow.threads.values())),
            3,
            f'branches shared a thread: {self.slow.threads}',
        )

    def test_parallel_is_opt_in(self):
        """Every caller that predates this passes nothing and must behave as it did."""
        self._run(3, parallel=False)
        spans = sorted(self.slow.spans.values())
        # strict=False is the point: `spans[1:]` is one shorter, so pairing consecutive
        # spans is exactly the ragged case `strict=True` exists to reject.
        for a, b in zip(spans, spans[1:], strict=False):
            self.assertLessEqual(_overlap(a, b), 0, 'a run without parallel=True ran in parallel')

    def test_a_parallel_step_reports_the_time_it_actually_took(self):
        """The work happens off this thread, so a local timer reads ~0 and every parallel
        step claims it took no time at all."""
        from ..models import NodeRun

        run = self._run(3)
        rows = NodeRun.objects.filter(run=run, node_id__startswith='b')
        self.assertTrue(rows)
        for r in rows:
            self.assertGreaterEqual(
                r.latency_ms or 0,
                int(self.slow.seconds * 1000 * 0.8),
                f'{r.node_id} reported {r.latency_ms}ms for {self.slow.seconds}s of work',
            )

    def test_the_cap_bounds_how_many_run_at_once(self):
        """Parallel steps multiply PEAK spend and burst into provider rate limits."""
        self._run(6)
        spans = list(self.slow.spans.values())
        peak = max(sum(1 for s in spans if s[0] <= t < s[1]) for t in [s[0] + 1e-4 for s in spans])
        self.assertLessEqual(
            peak, MAX_PARALLEL_STEPS, f'{peak} steps were in flight, cap is {MAX_PARALLEL_STEPS}'
        )
        self.assertEqual(len(self.slow.spans), 6, 'every branch still ran')


class ParkingNodesAreNeverParallelTests(unittest.TestCase):
    """Every node that can PARK the run must be excluded from parallel waves.

    Pinned as a RELATION rather than a literal list because the literal is what drifted:
    `launch_run` was named by hand in `_NEVER_PARALLEL` and again in the approve guard, and
    when `await_tickets` arrived — a second node that parks through the same PauseSignal —
    both lists silently went on meaning only the first. Beside a wave sibling, that node's
    pause aborts the wave and the sibling's finished work is thrown away and re-run.
    """

    def test_every_machine_parked_node_type_is_never_parallel(self):
        # `run_builder` first: `exec_launch` reaches back through `rb_ns` and importing it
        # cold is a circular import. Production always builds the graph via `run_builder`
        # (and `api_workflow_trigger` imports the constant lazily inside its handler), so
        # this is an artifact of importing it first, not a defect in the module.
        from agentbuilder import run_builder  # noqa: F401
        from agentbuilder.exec_launch import MACHINE_PARKED_NODE_TYPES
        from agentbuilder.workflow.waves import _NEVER_PARALLEL

        missing = MACHINE_PARKED_NODE_TYPES - _NEVER_PARALLEL
        self.assertEqual(
            missing,
            set(),
            f'{sorted(missing)} park the run but may still be scheduled into a wave',
        )

    def test_a_human_gate_is_never_parallel_either(self):
        from agentbuilder.workflow.waves import _NEVER_PARALLEL

        self.assertIn('gate', _NEVER_PARALLEL)
