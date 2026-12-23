"""Cross-engine parity: the CLOUD half of the harness (see services/workflow_parity_cases.py).

The two workflow engines in this repo are meant to be mirrors, and nothing mechanical
said so — the generic-agent-steps epic landed on the desktop engine and never reached
here, and every existing workflow test asserts against ONE plane's storage, so none of
them could notice. This module runs the shared behavioural cases against the cloud
executor; its twin (`orchestrator/tests/test_engine_parity.py`) runs the SAME cases
against the local engine. A behaviour that exists on only one plane goes red on the
other, by name.

A RED case here is the harness working. It means the cloud engine does not do something
the product's other engine does, and the fix is in the engine — never in the case. There
is no skip and no xfail on purpose: a case quietly excused restores exactly the blindness
this pair exists to remove.

Nothing case-specific lives here. This file is only the adapter: builder-shaped nodes
through THIS plane's `_translate`, the shared stub nodes plus this plane's real agent
step, the model replaced by the case's script, and NodeRuns read back into the
plane-neutral `{node_id: outputs}` the case checks.

    bash infra/scripts/backend_tests.sh agentbuilder.tests.test_engine_parity
"""

import json
import os
import sys
import types
from unittest import mock

from django.contrib.auth import get_user_model
from django.test import TestCase

# The cases module is plane-neutral and therefore lives at services/, outside both
# engines — three levels up from this file (agentbuilder -> backend -> services). The
# Django app only ever has services/backend on its path, so add it here rather than
# copying the spec into this plane, which is the drift the harness exists to catch.
sys.path.insert(
    0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
)

import workflow_parity_cases as parity  # noqa: E402

from agentbuilder import run_builder  # noqa: E402
from agentbuilder.models import Skill  # noqa: E402
from agentbuilder.tests.model_stream import Stream  # noqa: E402
from agentbuilder.workflow import run_workflow  # noqa: E402
from devtools.models import Project  # noqa: E402


def _canned_review(*_args, **_kwargs):
    """A review the plane can actually complete, so a case that lands in review mode is
    identifiable by its OUTPUT SHAPE rather than by an unrelated network failure."""
    return types.SimpleNamespace(summary='parity review', findings=[])


class _ScriptedClient:
    """The case's script, installed where the Anthropic SDK client sits
    (`vendor_http.anthropic_client` → `anthropic.Anthropic`) — BELOW `llm._run_agent`'s
    metrics seam, so the real `_run_agent` runs and `metrics.one_pass` reads the usage off
    the response it gets.

    This runner used to patch `run_builder._run_agent` itself. That faked the seam away:
    no cloud pass could ever write a metrics event under the harness, so the metrics
    parity cases were red here by construction while `test_node_metrics` (which fakes
    at THIS level) was green. `messages.stream` is the whole surface the loop uses."""

    def __init__(self, replies):
        self._next = parity.scripted_model(replies)
        self.messages = self

    def stream(self, **_kwargs):
        reply = self._next()
        usage = reply.usage and types.SimpleNamespace(
            # Anthropic's `input_tokens` EXCLUDES the two cache counts — PR-1 §9.
            input_tokens=reply.usage.input_tokens,
            output_tokens=reply.usage.output_tokens,
            cache_read_input_tokens=reply.usage.cache_read,
            cache_creation_input_tokens=0,
        )
        return Stream(
            types.SimpleNamespace(
                content=[types.SimpleNamespace(type='text', text=reply.text)],
                stop_reason='end_turn',
                usage=usage,
            )
        )


class EngineParityTests(TestCase):
    def setUp(self):
        User = get_user_model()
        self.user = User.objects.create_user(username='parity', password='pw')
        self.project = Project.objects.create(name='parity', owner=self.user, github_repo='o/r')

    def _nodes_with_skill(self, case):
        """Swap the case's SKILL placeholder for a skill created on THIS plane declaring
        what the case says it returns — the declaration is what makes a step shaped."""
        if not case.skill_returns:
            return case.nodes
        skill = Skill.objects.create(
            owner=self.user,
            project=self.project,
            name='parity',
            body='parity skill body',
            returns=list(case.skill_returns),
        )
        out = []
        for n in case.nodes:
            cfg = dict((n.get('config') or {}).get('cfg') or {})
            if cfg.get('skills') == parity.SKILL:
                # A JSON STRING, not a list: the canvas stores skill ids that way and both
                # planes' `_parse_list` json.loads it — handed a real list it returns [],
                # and the step would silently run unshaped.
                cfg['skills'] = json.dumps([skill.id])
            out.append({**n, 'config': {'cfg': cfg}})
        return out

    def _run(self, case):
        registry = dict(parity.STUB_NODES)
        registry['agent'] = run_builder.AgentExec(self.project)
        # `transform` and `condition` are this plane's REAL executors, not stubs: they
        # are product node types (deterministic shaping and deciding), and a stub would
        # prove only that the harness can shape a list.
        registry['transform'] = run_builder.TransformExec()
        registry['condition'] = run_builder.ConditionExec()
        # `query` and `dest` are this plane's real adapters over the shared executor, with
        # the driver swapped for the kit's resolver — the same seam the local runner uses.
        registry['query'] = run_builder.QueryExec(parity.database_resolver())
        registry['dest'] = run_builder.DestExec(parity.database_resolver())
        definition = types.SimpleNamespace(
            nodes=self._nodes_with_skill(case), edges=list(case.edges)
        )
        nodes, edges = run_builder._translate(definition)
        with (
            mock.patch('anthropic.Anthropic', return_value=_ScriptedClient(case.replies)),
            mock.patch.object(run_builder, '_review_diff', _canned_review),
            mock.patch.object(run_builder, '_anthropic_key', lambda _p: 'parity-key'),
        ):
            run = run_workflow(
                owner=self.user,
                project=self.project,
                nodes=nodes,
                edges=edges,
                node_registry=registry,
                trigger_payload=dict(case.trigger_payload),
            )
        node_runs = list(run.node_runs.all())
        outputs = {nr.node_id: nr.outputs for nr in node_runs if nr.outputs is not None}
        # The node-level view a case's optional `check_nodes` reads: status, error and
        # trace live on THIS plane's NodeRun row, and none of them reach `outputs` — a
        # skipped node and a node that ran and returned nothing are the same {} there.
        nodes = {
            nr.node_id: {
                'status': str(nr.status),
                'error': nr.error,
                'outputs': nr.outputs or {},
                'trace': nr.trace or [],
            }
            for nr in node_runs
        }
        # `str(...)`: this plane's status is a TextChoices member. It compares equal to the
        # plain string, but a case's failure message would print `WorkflowRun.Status.DONE`
        # and read like a plane-specific mismatch rather than the behaviour that broke.
        return outputs, str(run.status), nodes

    def test_parity_cases(self):
        for case in parity.CASES:
            with self.subTest(case=case.name):
                # One project for the whole suite: every read is scoped to the run a case
                # just created, and each case makes its own skill, so cases cannot see
                # each other's rows.
                outputs, status, nodes = self._run(case)
                case.check(outputs, status)
                if case.check_nodes:
                    case.check_nodes(nodes)


if __name__ == '__main__':  # pragma: no cover
    raise SystemExit(
        'run via: bash infra/scripts/backend_tests.sh agentbuilder.tests.test_engine_parity'
    )
