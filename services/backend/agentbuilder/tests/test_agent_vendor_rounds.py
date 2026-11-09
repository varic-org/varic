"""The workflow agent node on a non-Anthropic vendor (ONE_MODEL_LAYER_PLAN P3b).

`utility_llm.route` elects the vendor the step's model belongs to; when that vendor is lit via VARIC_HTTP_PROVIDERS AND the 'agent' surface via
VARIC_HTTP_SURFACES (both EMPTY everywhere today), the SAME agent-step prompts run
through `llm_core.providers.vendor_tools.tool_round` (tools selected) or
`llm_core.providers.vendor_complete.complete` (tool-less) on the project's OWN key. These pin
both sides of the switch: dark = today's named refusal, untouched; lit = the vendor
runs the node's own contract (tool cap included) and a VendorRefused fails the node
with its sentence (B5/R251 — never the stub swallow).

Hermetic: env via patch.dict, the loop seams via patches of
`llm_core.providers.vendor_tools.tool_round` / `llm_core.providers.vendor_complete.complete` (agent_vendor
looks both up at call time), key/skill lookups on `run_builder` as the sibling suites
do. No DB, no network — even the unpatched missing-key case refuses inside the seam
before any HTTP.
Run: infra/scripts/backend_tests.sh agentbuilder.tests.test_agent_vendor_rounds
"""

import os
import unittest
from unittest.mock import patch

from devtools import model_catalog_gen as _catalog
from llm_core.providers.vendor_complete import CompletionResult, VendorRefused
from llm_core.providers.vendor_tools import RoundResult

from ..contracts import NodeContext
from ..run_builder import MAX_TOOL_CALLS_PER_STEP, AgentExec  # the one address
from ..workflow.executor import NodeFailure

_OPENAI_MID = _catalog.model_for_tier('mid', 'openai')
_OPENAI_BEST = _catalog.model_for_tier('best', 'openai')


class _Cred:
    """The credential row's two reads, both of them. `endpoint` is the connected-server
    blob — `{}` is "no server connected", which is what every project here is; a double
    missing it made the target resolver raise where the real row answers."""

    def __init__(self, keys):
        self.extra_provider_keys = keys
        self.endpoint = {}


class _Project:
    def __init__(self, pin='', keys=None):
        self.provider_pin = pin
        self.credential = _Cred(keys) if keys is not None else None
        self.github_repo = ''


class _Connector:
    """A GitHub connector double: read_source is the only call read_file makes."""

    def __init__(self, content='FILE BODY'):
        self.content = content
        self.reads = []

    def read_source(self, kind, args):
        self.reads.append((kind, args))
        return self.content


def _ctx(**config):
    # A step naming no model reads the project default off its harness (a DB row); these
    # doubles have none, so each step names the model it runs.
    config.setdefault('model', _OPENAI_MID)
    return NodeContext(node_id='agent', node_type='agent', config=config, inputs=config)


def _env(providers='', surfaces=''):
    """Pin both dark-launch keys for one test — ''/'' is the shipped default."""
    return patch.dict(
        os.environ, {'VARIC_HTTP_PROVIDERS': providers, 'VARIC_HTTP_SURFACES': surfaces}
    )


def _round(text='', calls=()):
    return RoundResult(
        text, list(calls), 'tool_use' if calls else 'end_turn', 'gpt-5.6-luna', 10, 5
    )


def _call(path, cid='t1'):
    return {'id': cid, 'name': 'read_file', 'input': {'path': path}}


class DarkDefaultTests(unittest.TestCase):
    def test_default_env_keeps_the_named_refusal_and_never_dispatches(self):
        with (
            _env('', ''),
            patch('agentbuilder.run_builder._anthropic_key', return_value='sk-ant-metered'),
            patch('llm_core.providers.vendor_tools.tool_round') as tool_round,
            patch('llm_core.providers.vendor_complete.complete') as complete,
        ):
            with self.assertRaises(NodeFailure) as raised:
                AgentExec(_Project('openai', keys={'openai': 'sk-oai'})).run(
                    _ctx(input='summarize the thread')
                )
        msg = str(raised.exception)
        self.assertIn('openai', msg.lower())  # names the vendor that is not lit here
        self.assertEqual(raised.exception.error_kind, 'agent')
        tool_round.assert_not_called()
        complete.assert_not_called()

    def test_provider_lit_without_the_agent_surface_still_refuses(self):
        """The two-key rule: enabled_providers alone must not light this surface."""
        with (
            _env('openai', ''),
            patch('agentbuilder.run_builder._anthropic_key', return_value='sk-ant-metered'),
            patch('llm_core.providers.vendor_complete.complete') as complete,
        ):
            with self.assertRaises(NodeFailure) as raised:
                AgentExec(_Project('openai', keys={'openai': 'sk-oai'})).run(_ctx(input='x'))
        self.assertIn('openai', str(raised.exception).lower())
        complete.assert_not_called()

    def test_surface_lit_without_the_provider_still_refuses(self):
        with (
            _env('', 'agent'),
            patch('agentbuilder.run_builder._anthropic_key', return_value='sk-ant-metered'),
            patch('llm_core.providers.vendor_complete.complete') as complete,
        ):
            with self.assertRaises(NodeFailure) as raised:
                AgentExec(_Project('google', keys={'google': 'g-key'})).run(
                    _ctx(input='x', model=_catalog.model_for_tier('mid', 'google'))
                )
        self.assertIn('google', str(raised.exception).lower())
        complete.assert_not_called()


class LitVendorTests(unittest.TestCase):
    def test_a_step_with_one_tool_round_completes_and_its_output_parses(self):
        """Round 1 calls read_file, the runtime serves it through the connector,
        round 2 answers — and the node's consumers get the final text under
        `output`, exactly the anthropic path's contract."""
        connector = _Connector('FILE BODY')
        rounds = [_round(calls=[_call('a.py')]), _round('the answer')]
        with (
            _env('openai', 'agent'),
            # No Anthropic key AT ALL: the vendor branch must run anyway, on its own key.
            patch('agentbuilder.run_builder._anthropic_key', return_value=''),
            patch('llm_core.providers.vendor_tools.tool_round', side_effect=rounds) as tool_round,
        ):
            out = AgentExec(
                _Project('openai', keys={'openai': 'sk-oai'}),
                github=lambda cid=None: connector,
            ).run(
                _ctx(
                    input='review this',
                    tools=['read_file'],
                    connection='c-1',
                    repo='o/r',
                    ref='main',
                )
            )
        self.assertEqual(out, {'output': 'the answer', 'agent': True})
        self.assertEqual(tool_round.call_count, 2)
        (provider, model, api_key, messages, tools), kwargs = tool_round.call_args
        self.assertEqual(provider, 'openai')
        self.assertEqual(api_key, 'sk-oai')  # the project's OWN vendor key, no fallback
        self.assertFalse(model.startswith('claude'))
        self.assertEqual([t['name'] for t in tools], ['read_file'])
        # the transcript round-tripped: the tool result carries what the connector read
        self.assertIn('FILE BODY', str(messages))
        self.assertEqual(connector.reads[0][1]['path'], 'a.py')
        self.assertIn('You are an autonomous agent step', kwargs['system'])

    def _tooled(self, rounds):
        with (
            _env('openai', 'agent'),
            patch('agentbuilder.run_builder._anthropic_key', return_value=''),
            patch('llm_core.providers.vendor_tools.tool_round', side_effect=rounds) as tool_round,
        ):
            out = AgentExec(
                _Project('openai', keys={'openai': 'sk-oai'}),
                github=lambda cid=None: _Connector(),
            ).run(_ctx(input='review this', tools=['read_file'], connection='c-1', repo='o/r'))
        return out, tool_round

    def test_a_step_that_writes_nothing_after_its_tools_is_asked_once_for_the_answer(self):
        from llm_core import budget

        out, tool_round = self._tooled([_round(calls=[_call('a.py')]), _round(), _round('done')])
        self.assertEqual(out, {'output': 'done', 'agent': True})
        self.assertEqual(tool_round.call_count, 3)
        self.assertIn(budget.NUDGE_ANSWER, str(tool_round.call_args[0][3][-1]))

    def test_a_step_that_writes_nothing_twice_fails_by_name_never_done_and_empty(self):
        with self.assertRaises(NodeFailure) as raised:
            self._tooled([_round(calls=[_call('a.py')]), _round(), _round()])
        self.assertIn('returned nothing', str(raised.exception))

    def test_a_toolless_step_runs_one_completion_not_a_loop(self):
        with (
            _env('openai', 'agent'),
            patch('agentbuilder.run_builder._anthropic_key', return_value=''),
            patch('llm_core.providers.vendor_tools.tool_round') as tool_round,
            patch(
                'llm_core.providers.vendor_complete.complete',
                return_value=CompletionResult('hi', 'gpt-5.6-luna'),
            ) as complete,
        ):
            out = AgentExec(_Project('openai', keys={'openai': 'sk-oai'})).run(
                _ctx(input='summarize', instructions='be brief')
            )
        self.assertEqual(out, {'output': 'hi', 'agent': True})
        tool_round.assert_not_called()
        (provider, model, api_key, prompt), kwargs = complete.call_args
        self.assertEqual((provider, api_key), ('openai', 'sk-oai'))
        self.assertIn('INSTRUCTION:\nbe brief', prompt)  # the SAME prompt words
        self.assertIn('You are an autonomous agent step', kwargs['system'])

    def test_a_configured_model_of_the_pins_own_provider_wins(self):
        with (
            _env('openai', 'agent'),
            patch(
                'llm_core.providers.vendor_complete.complete',
                return_value=CompletionResult('hi', _OPENAI_BEST),
            ) as complete,
        ):
            AgentExec(_Project('openai', keys={'openai': 'sk-oai'})).run(
                _ctx(input='x', model=_OPENAI_BEST)
            )
        self.assertEqual(complete.call_args[0][1], _OPENAI_BEST)

    def test_a_foreign_or_unknown_model_falls_to_the_mid_tier(self):
        for configured in ('claude-haiku-4-5-20251001', 'opus', 'byo-mystery-model'):
            with self.subTest(configured=configured):
                with (
                    _env('openai', 'agent'),
                    patch(
                        'llm_core.providers.vendor_complete.complete',
                        return_value=CompletionResult('hi', _OPENAI_MID),
                    ) as complete,
                ):
                    AgentExec(_Project('openai', keys={'openai': 'sk-oai'})).run(
                        _ctx(input='x', model=configured)
                    )
                self.assertEqual(complete.call_args[0][1], _OPENAI_MID)

    def test_the_tool_budget_caps_the_loop_and_says_so(self):
        """After MAX_TOOL_CALLS_PER_STEP calls the model is told to answer with what
        it has — the cap is reported in the trace, never silently applied."""
        connector = _Connector()
        rounds = [
            _round(calls=[_call('f.py', f't{i}')]) for i in range(MAX_TOOL_CALLS_PER_STEP)
        ] + [_round('capped answer')]
        ctx = _ctx(input='dig in', tools=['read_file'], connection='c-1', repo='o/r', ref='main')
        with (
            _env('openai', 'agent'),
            patch('llm_core.providers.vendor_tools.tool_round', side_effect=rounds) as tool_round,
        ):
            out = AgentExec(
                _Project('openai', keys={'openai': 'sk-oai'}),
                github=lambda cid=None: connector,
            ).run(ctx)
        self.assertEqual(out, {'output': 'capped answer', 'agent': True})
        self.assertEqual(tool_round.call_count, MAX_TOOL_CALLS_PER_STEP + 1)
        self.assertIn('tools_capped', [e.get('kind') for e in ctx.trace])
        final_messages = tool_round.call_args[0][3]
        self.assertIn('budget', str(final_messages[-1]))  # the answer-now nudge


class VendorRefusedTests(unittest.TestCase):
    def test_a_refusal_fails_the_node_with_its_sentence_not_the_stub(self):
        """The free-form path's except-branch degrades errors into a stub output
        (the Slack lane's no-silence rule); a VendorRefused landing there would
        bury a named refusal in a junk reply. It must surface as a failed node."""
        refusal = VendorRefused(
            'openai',
            'OpenAI rejected this credential (401) — '
            'reconnect the OpenAI key for this project and retry.',
        )
        with (
            _env('openai', 'agent'),
            patch('llm_core.providers.vendor_complete.complete', side_effect=refusal),
        ):
            with self.assertRaises(NodeFailure) as raised:
                AgentExec(_Project('openai', keys={'openai': 'sk-oai'})).run(_ctx(input='x'))
        self.assertIn('reconnect the OpenAI key', str(raised.exception))
        self.assertEqual(raised.exception.error_kind, 'agent')

    def test_a_refusal_mid_tool_loop_fails_the_node_too(self):
        with (
            _env('openai', 'agent'),
            patch(
                'llm_core.providers.vendor_tools.tool_round',
                side_effect=VendorRefused(
                    'openai', 'OpenAI is rate-limiting this key — retry shortly.'
                ),
            ),
        ):
            with self.assertRaises(NodeFailure) as raised:
                AgentExec(
                    _Project('openai', keys={'openai': 'sk-oai'}),
                    github=lambda cid=None: _Connector(),
                ).run(_ctx(input='x', tools=['read_file'], connection='c-1', repo='o/r'))
        self.assertIn('rate-limiting', str(raised.exception))
        self.assertEqual(raised.exception.error_kind, 'agent')

    def test_a_missing_vendor_key_is_a_refusal_naming_the_credential(self):
        # deliberately unpatched: the seam itself refuses a missing key before HTTP
        with _env('openai', 'agent'):
            with self.assertRaises(NodeFailure) as raised:
                AgentExec(_Project('openai', keys={})).run(_ctx(input='x'))
        self.assertIn('no OpenAI credential', str(raised.exception))

    def test_any_other_error_keeps_the_freeform_degrade(self):
        """Only a REFUSAL fails the node; a transport blowup keeps the existing
        stub-and-say-so contract (the Slack lane must never end in silence)."""
        with (
            _env('openai', 'agent'),
            patch('llm_core.providers.vendor_complete.complete', side_effect=RuntimeError('boom')),
        ):
            out = AgentExec(_Project('openai', keys={'openai': 'sk-oai'})).run(_ctx(input='x'))
        self.assertTrue(out['stub'])
        self.assertIn('boom', out['note'])


if __name__ == '__main__':
    unittest.main()
