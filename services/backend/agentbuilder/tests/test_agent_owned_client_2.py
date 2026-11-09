"""The cloud plane's two loops on the owned MCP client, continued (500-line wall).

Sibling of `test_agent_owned_client.py`, which holds the fixtures (`_Sourced`, `_Server`)
and the Anthropic-loop cases. Here: the openai/google vendor loop, and the stub path —
what a step that DEGRADES still carries. Same seam, same fakes, same rule about what
this file can and cannot prove.

Run:
    bash infra/scripts/backend_tests.sh agentbuilder.tests.test_agent_owned_client_2
"""

import os
from unittest.mock import patch

from llm_core import budget
from llm_core.providers.vendor_complete import CompletionResult
from llm_core.providers.vendor_tools import RoundResult
from llm_core.sources.mcp_sdk import SourceDown

from ..agent_tools import MAX_TOOL_CALLS_PER_STEP
from ..models import Connection
from .test_agent_owned_client import LIT_OPENAI, _round, _Sourced
from .test_agent_tools import _reply, _text, _use


class OnlyTheSourcesTheNodeNamedTests(_Sourced):
    """`sources_selected` on the node: a step restricted to a subset of the project's
    connections dials only those. A deselected row is a CHOICE, not a gap — it is in
    neither `used` nor `not_reached`, so `with_facts` does not clamp the confidence over
    it and the brief does not tell the model to write "not checked". A selected id with
    no row behind it IS a gap: named as not a connection of this project on the event and
    the output, the way any source that could not be asked is (R330)."""

    CFG = {
        'input': 'why is it broken',
        'instructions': 'find it',
        'model': 'claude-haiku-4-5-20251001',
    }

    def _id(self, name):
        return Connection.objects.get(project=self.project, name=name).id

    def test_only_the_chosen_source_is_dialled_and_the_other_is_in_neither_list(self):
        self._source('acme logs')
        self._source('sentry')
        _out, ctx, client, _ = self._run(
            {
                **self.CFG,
                'use_project_sources': 'true',
                'sources_selected': f'[{self._id("sentry")}]',
            },
            [_reply([_text('from sentry alone')])],
        )
        self.assertEqual([s['name'] for s in self.dialled], ['sentry'])
        self.assertEqual(
            [t['name'] for t in client.messages.calls[0]['tools']], ['sentry__search_logs']
        )
        events = self._of(ctx, 'sources')
        self.assertEqual(len(events), 1)
        self.assertEqual(events[0]['used'], ['sentry'])
        self.assertEqual(events[0]['not_reached'], [])

    def test_the_switch_as_a_real_bool_reads_the_selection_the_same_way(self):
        self._source('acme logs')
        self._source('sentry')
        _out, ctx, _client, _ = self._run(
            {
                **self.CFG,
                'use_project_sources': True,
                'sources_selected': f'[{self._id("acme logs")}]',
            },
            [_reply([_text('x')])],
        )
        self.assertEqual([s['name'] for s in self.dialled], ['acme logs'])
        self.assertEqual(self._of(ctx, 'sources')[0]['used'], ['acme logs'])
        self.assertEqual(self._of(ctx, 'sources')[0]['not_reached'], [])

    def test_a_selected_id_with_no_row_is_named_as_removed_on_the_event_and_the_output(self):
        self._source('acme logs')
        out, ctx, _client, _ = self._run(
            {
                **self.CFG,
                'use_project_sources': 'true',
                'sources_selected': f'[{self._id("acme logs")}, 99999]',
            },
            [_reply([_text('x')])],
        )
        self.assertEqual([s['name'] for s in self.dialled], ['acme logs'])
        reported = self._of(ctx, 'sources')[0]
        self.assertEqual(reported['used'], ['acme logs'])
        self.assertEqual(
            reported['not_reached'],
            [{'name': 'source #99999', 'reason': 'not a connection of this project'}],
        )
        self.assertEqual(out['not_reached'], ['source #99999 — not a connection of this project'])


class TheStubPathStillCarriesTheFactsTests(_Sourced):
    """A model failure degrades to a stub (the Slack lane's no-silence rule) — and the
    stub is still an OUTPUT: the resolver's `not_reached[]` reaches it like any other,
    so a reader of a failed step sees which sources were never asked. `sources_used` is
    written only when a server was actually dialled; a runtime with nothing answering has
    nothing to report and must not write a row saying "0 calls" as if it had asked."""

    CFG = {
        'input': 'why is it broken',
        'instructions': 'find it',
        'model': 'claude-haiku-4-5-20251001',
    }

    def test_a_free_form_stub_carries_not_reached_and_no_sources_used(self):
        self._source(enabled=False)
        out, ctx, _client, _ = self._run(
            {**self.CFG, 'use_project_sources': True},
            [RuntimeError('Error code: 529 - overloaded')],
        )
        self.assertTrue(out.get('stub'))
        self.assertIn('overloaded', out['note'])
        self.assertEqual(out['not_reached'], ['acme logs — turned off in Integrations'])
        self.assertEqual(self._of(ctx, 'sources_used'), [])

    def test_a_shaped_stub_carries_the_runtimes_drop_too(self):
        self._source(fail=SourceDown('rejected the stored credential (401)'))
        with patch(
            'agentbuilder.run_builder._skill_returns', return_value=['diagnosis', 'confidence']
        ):
            out, ctx, _client, _ = self._run(
                {**self.CFG, 'use_project_sources': True, 'skills': '["1"]'},
                [RuntimeError('Error code: 529 - overloaded')],
            )
        self.assertTrue(out.get('stub'))
        self.assertEqual(out['not_reached'], ['acme logs — rejected the stored credential (401)'])
        self.assertEqual(self._of(ctx, 'sources_used'), [])

    def test_sources_used_is_written_only_when_a_server_answered(self):
        """Two sources, both dropped at the handshake, the step answers from the code:
        `sources` names them, `not_reached` carries them, and no `sources_used` row
        claims a report about servers that were never reached."""
        self._source('alpha', fail=SourceDown('could not be reached (connection refused)'))
        self._source('beta', fail=SourceDown('did not answer within 41 s'))
        out, ctx, _client, _ = self._run(
            {**self.CFG, 'use_project_sources': True}, [_reply([_text('from the code alone')])]
        )
        self.assertEqual(out['output'], 'from the code alone')
        self.assertEqual(len(out['not_reached']), 2)
        self.assertEqual(self._of(ctx, 'sources_used'), [])
        self.assertEqual(self._of(ctx, 'sources')[0]['used'], [])

    def test_a_server_that_answered_and_died_mid_step_is_still_reported(self):
        """The row is about what was DIALLED, not what is still up: a server that
        answered its handshake, took a call and then dropped is in `sources_used`."""
        server = self._source()

        async def dying(name, args, timeout):
            raise SourceDown('closed the connection mid-call')

        server.call_tool = dying
        out, ctx, _client, _ = self._run(
            {**self.CFG, 'use_project_sources': True},
            [
                _reply([_use('t1', 'acme-logs__search_logs', query='a')], 'tool_use'),
                _reply([_text('answered anyway')]),
            ],
        )
        self.assertEqual(out['output'], 'answered anyway')
        self.assertEqual(len(self._of(ctx, 'sources_used')), 1)
        self.assertEqual(self._of(ctx, 'sources_unreachable')[0]['names'], ['acme logs'])


class TheOwnedClientOnTheVendorLoopTests(_Sourced):
    """The cloud openai/google loop never had a connector: the owned runtime rides in the
    `Composite`, the `sources_unavailable` refusal is gone, and `with_facts` runs here too."""

    def setUp(self):
        super().setUp()
        self.project.provider_pin = 'openai'
        self.project.save(update_fields=['provider_pin'])
        for target in ('devtools.vendor_route.vendor_key',):
            p = patch(target, return_value='sk-oai')
            p.start()
            self.addCleanup(p.stop)

    def _vendor_run(self, cfg, rounds=None, complete=None):
        env = {**LIT_OPENAI}
        # `metrics.emit` writes to the step the EXECUTOR binds; this fixture drives
        # `AgentExec` directly, so the pass event is captured at the seam instead.
        passes = []
        with (
            patch.dict(os.environ, env),
            patch('llm_core.providers.vendor_tools.tool_round', side_effect=rounds or []) as tr,
            patch('llm_core.providers.vendor_complete.complete', side_effect=complete or []) as vc,
            patch('agentbuilder.metrics.emit', side_effect=passes.append),
        ):
            out, ctx, _client, self.reads = self._run(cfg, [])
        for event in passes:  # `ctx.trace` is a copy; the events join through the door
            ctx.emit(event)
        return out, ctx, tr, vc

    def test_the_sources_ride_in_the_round_and_the_refusal_is_gone(self):
        server = self._source()
        out, ctx, tr, _ = self._vendor_run(
            {'input': 'why', 'instructions': 'find it', 'use_project_sources': True},
            rounds=[
                _round(
                    calls=[{'id': 'c1', 'name': 'acme-logs__search_logs', 'input': {'query': 'q'}}]
                ),
                _round('the answer'),
            ],
        )
        self.assertEqual(out['output'], 'the answer')
        self.assertEqual(self._of(ctx, 'sources_unavailable'), [])
        self.assertEqual(tr.call_count, 2)
        (_p, _m, _k, messages, tools), kwargs = tr.call_args_list[0]
        self.assertEqual([t['name'] for t in tools], ['acme-logs__search_logs'])
        self.assertEqual(kwargs['max_tokens'], budget.CEILING)
        self.assertIn('SOURCES you may ask, by name: acme logs', kwargs['system'])
        self.assertEqual(server.calls, [('search_logs', {'query': 'q'})])
        self.assertIn('acme logs search_logs says q', str(tr.call_args_list[1][0][3]))
        self.assertEqual(len(self._of(ctx, 'sources')), 1)
        self.assertEqual(self._of(ctx, 'sources_used')[0]['tools'], ['acme logs · search_logs'])
        self.assertTrue([e for e in self._of(ctx, 'tool') if e.get('source') == 'acme logs'])
        self.assertEqual(len(self.dialled), 1)
        # the pass's `calls` counts what it called BESIDES the model — source calls too
        self.assertEqual(self._of(ctx, 'metrics')[0]['calls'], 1)

    def test_the_vendor_rounds_cache_counts_reach_the_metrics_event(self):
        self._source()
        cached = RoundResult(
            'the answer', [], 'end_turn', 'gpt-x', 50, 5, cache_read=3000, cache_write=700
        )
        _out, ctx, _tr, _ = self._vendor_run(
            {'input': 'why', 'instructions': 'find it', 'use_project_sources': True},
            rounds=[
                # the anthropic wire reports the counts on EVERY round (0 when nothing
                # cached); a round with no count would make the sum None by doctrine
                RoundResult(
                    '',
                    [{'id': 'c1', 'name': 'acme-logs__search_logs', 'input': {'query': 'q'}}],
                    'tool_use',
                    'gpt-x',
                    10,
                    5,
                    cache_read=0,
                    cache_write=0,
                ),
                cached,
            ],
        )
        (got,) = self._of(ctx, 'metrics')
        self.assertEqual(
            {k: got[k] for k in ('input_tokens', 'cache_read', 'cache_write', 'output_tokens')},
            {'input_tokens': 60, 'cache_read': 3000, 'cache_write': 700, 'output_tokens': 10},
        )

    def test_a_catalog_call_past_the_cap_is_refused_while_the_sources_stay_live(self):
        """The 12-call cap is a CAP on the vendor loop too: with a source still live the
        catalog leaves the offer, and a 13th `read_file` the model names anyway is
        refused with one `tool` row saying so — never executed."""
        self._source()
        reads = [
            _round(calls=[{'id': f't{i}', 'name': 'read_file', 'input': {'path': f'{i}.py'}}])
            for i in range(MAX_TOOL_CALLS_PER_STEP + 1)
        ]
        out, ctx, tr, _ = self._vendor_run(
            {
                'input': 'why',
                'instructions': 'dig',
                'use_project_sources': True,
                'tools': '["read_file"]',
                'repo': 'o/r',
                'ref': 'main',
            },
            rounds=[*reads, _round('capped answer')],
        )
        self.assertEqual(out['output'], 'capped answer')
        self.assertEqual(len(self.reads), MAX_TOOL_CALLS_PER_STEP, 'the 13th never ran')
        refused = [e for e in self._of(ctx, 'tool') if e.get('error') == 'withdrawn']
        self.assertEqual(len(refused), 1)
        self.assertEqual(refused[0]['tool'], 'read_file')
        self.assertEqual(len(self._of(ctx, 'tools_capped')), 1)
        # the catalog left the offer; the source stayed
        offered = [t['name'] for t in tr.call_args_list[-1][0][4]]
        self.assertEqual(offered, ['acme-logs__search_logs'])

    def test_a_vendors_refusal_of_a_catalog_tool_leaves_the_offer_and_is_reported_once(self):
        self._source()
        first = _round(calls=[{'id': 'c1', 'name': 'acme-logs__search_logs', 'input': {}}])
        first.withdrawn = [('read_file', 'refused by the vendor')]
        out, ctx, tr, _ = self._vendor_run(
            {
                'input': 'why',
                'instructions': 'dig',
                'use_project_sources': True,
                'tools': '["read_file"]',
                'repo': 'o/r',
                'ref': 'main',
            },
            rounds=[first, _round('done')],
        )
        self.assertEqual(out['output'], 'done')
        self.assertEqual(len(self._of(ctx, 'tools_withdrawn')), 1)
        self.assertEqual(self._of(ctx, 'tools_withdrawn')[0]['tools'], ['read_file'])
        self.assertEqual(
            [t['name'] for t in tr.call_args_list[0][0][4]], ['read_file', 'acme-logs__search_logs']
        )
        self.assertEqual(
            [t['name'] for t in tr.call_args_list[1][0][4]], ['acme-logs__search_logs']
        )

    def test_with_facts_runs_on_the_vendor_path(self):
        """R330 on the vendor loop, which used to skip it entirely: a turned-off source is
        written into `not_reached`, the top confidence is clamped and the cap is reported."""
        self._source(enabled=False)
        with patch(
            'agentbuilder.run_builder._skill_returns', return_value=['diagnosis', 'confidence']
        ):
            out, ctx, tr, vc = self._vendor_run(
                {
                    'input': 'why',
                    'instructions': 'find it',
                    'use_project_sources': True,
                    'skills': '["1"]',
                },
                complete=[
                    CompletionResult('{"diagnosis": "x", "confidence": "confirmed"}', 'gpt-x')
                ],
            )
        self.assertEqual(vc.call_count, 1)  # no live source, no catalog tool: one completion
        self.assertEqual(out['confidence'], 'plausible')
        self.assertEqual(out['not_reached'], ['acme logs — turned off in Integrations'])
        self.assertEqual(len(self._of(ctx, 'confidence_capped')), 1)
        self.assertEqual(self._of(ctx, 'sources')[0]['used'], [])
        self.assertEqual(self.dialled, [])

    def test_a_dead_source_lands_in_not_reached_on_the_vendor_path_too(self):
        self._source(fail=SourceDown('did not answer within 41 s'))
        out, ctx, tr, vc = self._vendor_run(
            {'input': 'why', 'instructions': 'find it', 'use_project_sources': True},
            complete=[CompletionResult('from the code alone', 'gpt-x')],
        )
        self.assertEqual(out['output'], 'from the code alone')
        self.assertEqual(out['not_reached'], ['acme logs — did not answer within 41 s'])
        self.assertEqual(tr.call_count, 0)
