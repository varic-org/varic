"""The cloud plane's two loops on the owned MCP client, the only client (OWNED_MCP_CLIENT_PLAN PR-3/5).

Through the real `AgentExec`, so every assertion is about what the step sends and reports
rather than about a helper in isolation. Hermetic in the way the plan prescribes: the
resolver and the runtime are the real ones over real `Connection` rows, and only the MCP
SERVER is faked — `llm_core.sources.build`'s `dial` seam hands the runtime an async
`McpSession`-shaped stand-in, so the bridge, the budget and the drop-alone are production
code. The model is the scripted `_FakeAnthropic` (Anthropic loop) or a scripted
`tool_round` (vendor loop). What is proven here is the SEAM; the real-wire, real-model
proof is recorded in the PR body, never here.

ONE PATH. Anthropic's server-side connector was the Anthropic loop's default until PR-5
and `test_agent_mcp.py` pinned its wire; both are gone. Source tools ride in `tools=` and
are executed by OUR loop on every cloud loop, so this file asserts the ABSENCE of the
vendor-side fields (`betas`, `mcp_servers`) on every request, that no environment key can
bring them back, and — what that file covered and still applies — that a step with the
switch off sends the request it always sent, the catalog and the sources travel in one
offer, a turned-off row is named and never dialled, and a vendor's 400 is the vendor's
words on the run and never a source written off as down.

Run:
    bash infra/scripts/backend_tests.sh agentbuilder.tests.test_agent_owned_client
"""

import json
import os
from unittest.mock import patch

from devtools.factories import public_dns
from llm_core import budget
from llm_core import sources as sources_mod
from llm_core.providers.vendor_tools import RoundResult
from llm_core.sources.loop_thread import SyncSession
from llm_core.sources.mcp_sdk import SourceDown

from ..agent_tools import MAX_TOOL_CALLS_PER_STEP
from ..models import Connection
from .test_agent_tools import _Base, _reply, _text, _use

_dns = public_dns()
setUpModule, tearDownModule = _dns.start, _dns.stop

LIT_OPENAI = {'VARIC_HTTP_PROVIDERS': 'openai', 'VARIC_HTTP_SURFACES': 'agent'}


class _Server:
    """An `McpSession`-shaped fake: what the owned client would have dialled."""

    def __init__(self, name, tools=('search_logs',), fail=None):
        self.name = name
        self._tools = [{'name': t, 'description': f'{t} tool', 'input_schema': {}} for t in tools]
        self.fail = fail
        self.calls = []

    async def open(self):
        if self.fail is not None:
            raise self.fail

    async def list_tools(self):
        return list(self._tools)

    async def call_tool(self, name, args, timeout):
        self.calls.append((name, dict(args)))
        return f'{self.name} {name} says {args.get("query", "")}', False

    async def close(self):
        pass


def _round(text='', calls=()):
    return RoundResult(text, list(calls), 'tool_use' if calls else 'end_turn', 'gpt-x', 10, 5)


class _Sourced(_Base):
    """`_Base` plus real source rows and the faked dial."""

    def setUp(self):
        super().setUp()
        dns = public_dns()
        dns.start()
        self.addCleanup(dns.stop)
        self.servers, self.dialled = {}, []
        real_build = sources_mod.build

        def dial(source, loop):
            self.dialled.append(source)
            return SyncSession(self.servers[source['name']], loop)

        p = patch.object(sources_mod, 'build', lambda *a, **k: real_build(*a, dial=dial, **k))
        p.start()
        self.addCleanup(p.stop)

    def _source(self, name='acme logs', headers=None, enabled=True, **server):
        c = Connection.objects.create(
            project=self.project,
            owner=self.user,
            integration='http',
            name=name,
            public_config={'transport': 'http', 'url': f'https://{name.replace(" ", "")}/mcp'},
            enabled=enabled,
        )
        if headers is not None:
            # EXACTLY how the form writes it: the map is a JSON STRING inside the secret
            # blob, which is itself encrypted JSON. Two decodes to read one header back.
            c.secret_config = {'headers': json.dumps(headers)}
            c.save(update_fields=['secret_config_enc'])
        self.servers[name] = _Server(name, **server)
        return self.servers[name]

    def _of(self, ctx, kind):
        return [e for e in ctx.trace if e.get('kind') == kind]


class TheOwnedClientOnTheAnthropicLoopTests(_Sourced):
    """The SDK client is an HTTP client for `messages.create` and nothing more (D2) —
    the sources are OUR tools, on the one path there is."""

    CFG = {
        'input': 'why is it broken',
        'instructions': 'find it',
        'model': 'claude-haiku-4-5-20251001',
    }

    def test_source_tools_ride_in_tools_and_never_the_beta_namespace(self):
        server = self._source()
        out, ctx, client, _ = self._run(
            {**self.CFG, 'use_project_sources': True},
            [
                _reply([_use('t1', 'acme-logs__search_logs', query='500s')], 'tool_use'),
                _reply([_text('cart.py:88 raises on an empty basket')]),
            ],
        )
        self.assertIn('cart.py:88', out['output'])
        for call in client.messages.calls:
            self.assertNotIn('betas', call)
            self.assertNotIn('mcp_servers', call)
        first = client.messages.calls[0]
        self.assertEqual([t['name'] for t in first['tools']], ['acme-logs__search_logs'])
        # Derived, not the old 4000: a hosted model with no prompt to speak of gets the ceiling.
        self.assertEqual(first['max_tokens'], budget.CEILING)
        # OUR loop executed the call and fed the server's answer back
        self.assertEqual(server.calls, [('search_logs', {'query': '500s'})])
        result = client.messages.calls[1]['messages'][-1]['content'][0]
        self.assertEqual(result['content'], 'acme logs search_logs says 500s')
        # ...and the run says so: offered once, one tool row naming its source, the report
        self.assertEqual(len(self._of(ctx, 'sources')), 1)
        self.assertEqual(self._of(ctx, 'sources')[0]['used'], ['acme logs'])
        rows = [e for e in self._of(ctx, 'tool') if e.get('source')]
        self.assertEqual(len(rows), 1)
        self.assertEqual(
            (rows[0]['tool'], rows[0]['source']), ('acme-logs__search_logs', 'acme logs')
        )
        self.assertIn('chars', rows[0])
        used = self._of(ctx, 'sources_used')
        self.assertEqual(len(used), 1)
        self.assertEqual((used[0]['calls'], used[0]['tools']), (1, ['acme logs · search_logs']))
        self.assertNotIn('not_reached', out)  # free text with every source reached: untouched

    def test_the_header_map_reaches_the_dial_whole(self):
        """R329 v1 on a REAL row: any scheme, `Sentry-Bearer` included, a second header
        beside it — forwarded verbatim, never refused as "cloud-unusable"."""
        self._source(headers={'Authorization': 'Sentry-Bearer test', 'X-Api-Key': 'k'})
        self._run({**self.CFG, 'use_project_sources': True}, [_reply([_text('ok')])])
        self.assertEqual(len(self.dialled), 1)
        self.assertEqual(
            self.dialled[0]['auth'],
            {
                'mode': 'headers',
                'headers': {'Authorization': 'Sentry-Bearer test', 'X-Api-Key': 'k'},
            },
        )

    def test_a_dead_source_is_dropped_alone_and_the_step_answers(self):
        """R337 through the cloud step: the handshake failure names ITS server with the
        session's own sentence; the other source is offered; the output carries the fact."""
        self._source('alpha')
        self._source('beta', fail=SourceDown('could not be reached (connection refused)'))
        out, ctx, client, _ = self._run(
            {**self.CFG, 'use_project_sources': True}, [_reply([_text('from alpha alone')])]
        )
        self.assertEqual(out['output'], 'from alpha alone')
        self.assertEqual(out['not_reached'], ['beta — could not be reached (connection refused)'])
        offered = self._of(ctx, 'sources')[0]
        self.assertEqual(offered['used'], ['alpha'])
        self.assertEqual(offered['not_reached'][0]['name'], 'beta')
        self.assertEqual(
            [t['name'] for t in client.messages.calls[0]['tools']], ['alpha__search_logs']
        )

    def test_a_call_cap_withdraws_the_sources_and_says_so_once(self):
        """R328 v1: the cap bites when WE make the call, the tools leave the next offer,
        a call the model still makes is refused with the sentence, and the step answers."""
        self._source()
        out, ctx, client, _ = self._run(
            {**self.CFG, 'use_project_sources': True, 'sources_call_cap': 1},
            [
                _reply([_use('t1', 'acme-logs__search_logs', query='a')], 'tool_use'),
                _reply([_use('t2', 'acme-logs__search_logs', query='b')], 'tool_use'),
                _reply([_text('answering with what I had')]),
            ],
        )
        self.assertEqual(out['output'], 'answering with what I had')
        capped = self._of(ctx, 'sources_capped')
        self.assertEqual(len(capped), 1)
        self.assertEqual(
            (capped[0]['ceiling'], capped[0]['calls'], capped[0]['cap']), ('calls', 1, 1)
        )
        # withdrawn: the second turn offers nothing, and the refused call is a tool row
        self.assertEqual(client.messages.calls[1]['tools'], [])
        refused = [e for e in self._of(ctx, 'tool') if e.get('error') == 'withdrawn']
        self.assertEqual(len(refused), 1)
        self.assertEqual(self.servers['acme logs'].calls, [('search_logs', {'query': 'a'})])

    def test_a_capped_reader_keeps_its_sources_and_a_13th_read_is_refused(self):
        """§4 on the Anthropic loop: at the catalog cap the catalog leaves the offer while
        a live source stays (no `tool_choice: none`), and a `read_file` the model names
        anyway is refused with one `tool` row — the cap is a cap, not advisory."""
        self._source()
        reads = [
            _reply([_use(f't{i}', 'read_file', path=f'{i}.py')], 'tool_use')
            for i in range(MAX_TOOL_CALLS_PER_STEP + 1)
        ]
        out, ctx, client, read_calls = self._run(
            {**self.CFG, 'use_project_sources': True, 'tools': '["read_file"]'},
            [*reads, _reply([_text('capped answer')])],
        )
        self.assertEqual(out['output'], 'capped answer')
        self.assertEqual(len(read_calls), MAX_TOOL_CALLS_PER_STEP, 'the 13th never ran')
        refused = [e for e in self._of(ctx, 'tool') if e.get('error') == 'withdrawn']
        self.assertEqual(len(refused), 1)
        self.assertEqual(len(self._of(ctx, 'tools_capped')), 1)
        held = client.messages.calls[MAX_TOOL_CALLS_PER_STEP]
        self.assertEqual([t['name'] for t in held['tools']], ['acme-logs__search_logs'])
        self.assertNotIn('tool_choice', held)

    def test_the_loop_is_bounded_when_a_model_keeps_naming_tools_it_does_not_have(self):
        """No family counts an unknown name toward its cap, so the loop itself has a
        round bound: catalog cap + source cap + 2, the vendor loop's rule."""
        self._source()
        junk = [_reply([_use(f't{i}', 'nope', x=i)], 'tool_use') for i in range(16)]
        out, ctx, client, _ = self._run(
            {**self.CFG, 'use_project_sources': True, 'sources_call_cap': 1},
            [*junk, _reply([_text('never reached')])],
        )
        self.assertEqual(len(client.messages.calls), MAX_TOOL_CALLS_PER_STEP + 1 + 2)
        self.assertNotIn('never reached', str(out))

    def test_a_shaped_step_gets_the_two_honest_fields_and_the_reply(self):
        """R330 on the cloud Anthropic path: the runtime's drop overwrites `not_reached`,
        the confidence is clamped and reported, and the reply is composed."""
        self._source(fail=SourceDown('rejected the stored credential (401)'))
        with patch(
            'agentbuilder.run_builder._skill_returns', return_value=['diagnosis', 'confidence']
        ):
            out, ctx, _client, _ = self._run(
                {**self.CFG, 'use_project_sources': True, 'skills': '["1"]'},
                [_reply([_text('{"diagnosis": "cart.py:88", "confidence": "confirmed"}')])],
            )
        self.assertEqual(out['confidence'], 'plausible')
        self.assertEqual(out['not_reached'], ['acme logs — rejected the stored credential (401)'])
        self.assertEqual(len(self._of(ctx, 'confidence_capped')), 1)
        self.assertIn('report', out)

    def test_there_is_one_client_and_no_key_that_picks_another(self):
        """D8's dark-launch key left with the connector (PR-5): whatever the environment
        says, the owned client is built and dialled, and no request carries a
        vendor-side field. The AST gate (`test_no_vendor_mcp_client`) pins the code; this
        pins the behaviour."""
        self._source()
        with patch.dict(os.environ, {'VARIC_SOURCES_CLIENT': 'connector'}):
            _out, ctx, client, _ = self._run(
                {**self.CFG, 'use_project_sources': True}, [_reply([_text('x')])]
            )
        self.assertEqual(len(self.dialled), 1)
        for call in client.messages.calls:
            self.assertNotIn('betas', call)
            self.assertNotIn('mcp_servers', call)
        self.assertEqual(self._of(ctx, 'sources')[0]['used'], ['acme logs'])

    def test_a_step_with_sources_off_dials_nothing_and_sends_the_request_it_always_sent(self):
        """The path carrying every pre-sources step is byte-identical: no dial, no `tools`
        key, no vendor-side field, no `sources` event."""
        self._source()
        out, ctx, client, _ = self._run(self.CFG, [_reply([_text('a diagnosis')])])
        self.assertEqual(out['output'], 'a diagnosis')
        self.assertEqual(self.dialled, [])
        self.assertEqual(len(client.messages.calls), 1)
        for key in ('tools', 'tool_choice', 'betas', 'mcp_servers'):
            self.assertNotIn(key, client.messages.calls[0])
        self.assertEqual(self._of(ctx, 'sources'), [])

    def test_the_catalog_and_the_sources_travel_in_one_offer(self):
        """A step can read the repo AND ask a source in the same turn. Offering only one
        would make the model choose between correlating and reading code."""
        self._source()
        _out, _ctx, client, _ = self._run(
            {**self.CFG, 'use_project_sources': True, 'tools': '["read_file"]'},
            [_reply([_text('done')])],
        )
        self.assertEqual(
            [t['name'] for t in client.messages.calls[0]['tools']],
            ['read_file', 'acme-logs__search_logs'],
        )

    def test_a_turned_off_source_is_not_dialled_and_is_named(self):
        """Turning a row off in Integrations bites at the RESOLVER: the row is never
        dialled, the `sources` event names it with the reason, and the output carries it
        — a step with nothing left to offer makes the single call, not an empty loop."""
        self._source(enabled=False)
        out, ctx, client, _ = self._run(
            {**self.CFG, 'use_project_sources': True}, [_reply([_text('from the code alone')])]
        )
        self.assertEqual(self.dialled, [])
        self.assertEqual(len(client.messages.calls), 1)
        self.assertNotIn('tools', client.messages.calls[0])
        reported = self._of(ctx, 'sources')[0]
        self.assertEqual(reported['used'], [])
        self.assertEqual(
            reported['not_reached'], [{'name': 'acme logs', 'reason': 'turned off in Integrations'}]
        )
        self.assertEqual(out['not_reached'], ['acme logs — turned off in Integrations'])

    def test_a_vendors_refusal_is_its_own_words_and_never_a_source_written_off(self):
        """The connector's text-matched classifier ("a 400 that mentions MCP means a source
        is down") left with it. A vendor's 400 is a wrong REQUEST: the free-form path
        degrades with the vendor's sentence on the run, and no source is reported
        unreachable for it — the source answered its handshake and is still listed."""
        self._source()
        out, ctx, _client, _ = self._run(
            {**self.CFG, 'use_project_sources': True},
            [RuntimeError('Error code: 400 - tools.0: Input tag does not match any expected tag')],
        )
        self.assertTrue(out.get('stub'))
        self.assertIn('does not match any expected tag', out['note'])
        self.assertEqual(self._of(ctx, 'sources_unreachable'), [])
        self.assertEqual(self._of(ctx, 'sources')[0]['not_reached'], [])


class ClosingRoundOffersThePreviousListTests(_Sourced):
    """Catalog capped while a source was live, then the source capped too: the closing
    `tool_choice: none` round re-offers the PREVIOUS round's list (the sources alone), not
    the catalog list from before it was withdrawn — a third distinct tools prefix would be
    a third cache write on a round that reads its answer and returns."""

    def test_the_closing_round_repeats_the_last_offer_and_writes_nothing_new(self):
        self._source()
        cap = MAX_TOOL_CALLS_PER_STEP
        replies = [
            _reply([_use(f't{i}', 'read_file', path=f'{i}.py')], 'tool_use') for i in range(cap)
        ]
        replies.append(_reply([_use('s1', 'acme-logs__search_logs', query='a')], 'tool_use'))
        replies.append(_reply([_text('answering with what I had')]))
        out, ctx, client, _ = self._run(
            {
                'tools': ['read_file'],
                'input': {},
                'use_project_sources': True,
                'sources_call_cap': 1,
            },
            replies,
        )
        self.assertEqual(out['output'], 'answering with what I had')
        calls = client.messages.calls
        self.assertEqual(len(calls), cap + 2)
        names = lambda c: [t['name'] for t in c['tools']]  # noqa: E731
        self.assertEqual(names(calls[cap]), ['acme-logs__search_logs'])  # catalog withdrawn
        self.assertEqual(calls[-1]['tool_choice'], {'type': 'none'})
        self.assertEqual(calls[-1]['tools'], calls[-2]['tools'])
        self.assertNotIn('cache_control', calls[-1])
        self.assertIn('cache_control', calls[-2])
