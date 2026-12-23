"""Cloud agent steps with TOOLS (WORKFLOW_PRIMITIVES_PLAN P1).

Until this landed, a cloud agent step could only think: everything it needed to DO had
to arrive as another hardcoded node type. A step now selects catalog tools the way it
already selects skills, and `read_file` reaches the project's repository through the
GitHub connector — there is no checkout on this plane.

The regressions these tests exist to catch, in order of how much they would cost:

1. **A tool-free step changing at all.** Almost every step selects no tools; if the
   request grew a `tools=` key, or the loop ran for steps that never asked for one, the
   blast radius would be every workflow in every project. `test_no_tools_*`.
2. **A tool failure taking the whole node down.** A missing path or a rate limit must
   come back to the model as an error RESULT so it can recover or say it could not —
   failing the step would throw away everything it had already read and reasoned about.
   `test_tool_error_*`.
3. **An unbounded loop.** A model that keeps calling a tool must hit a ceiling, and the
   ceiling must be visible in the trace rather than silently applied. `test_cap_*`.
4. **An unknown id being treated as permission.** A graph authored against a newer build
   names a tool this build does not have; it must be DROPPED (and reported), never
   passed through to the model as if it were real. `test_unknown_tool_*`.
5. **Reading the wrong code.** A step reviewing a PR that reads the default branch reads
   everything except the change under review. `test_reads_pr_head_ref`.

The Anthropic client is patched throughout — no key, no network.
"""

import json
import types
from pathlib import Path
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.test import SimpleTestCase, TestCase

from devtools.factories import builtin_harness
from devtools.models import Project

from .. import run_builder
from ..contracts import NodeContext
from ..models import Connection
from .model_stream import Stream


def _text(s):
    return types.SimpleNamespace(type='text', text=s)


def _use(tool_id, name, **args):
    return types.SimpleNamespace(type='tool_use', id=tool_id, name=name, input=args)


def _usage(input_tokens=100, output_tokens=20, cache_read=0, cache_write=0):
    """The SDK's `Usage` shape. Every scripted reply carries one by default so a step
    under test spends SOMETHING — a reply that must say nothing is built bare."""
    return types.SimpleNamespace(
        input_tokens=input_tokens,
        output_tokens=output_tokens,
        cache_read_input_tokens=cache_read,
        cache_creation_input_tokens=cache_write,
    )


def _reply(blocks, stop_reason='end_turn', usage=None):
    return types.SimpleNamespace(content=blocks, stop_reason=stop_reason, usage=usage or _usage())


class _FakeMessages:
    """Records every request and replies from a scripted queue."""

    def __init__(self, replies):
        self.replies = list(replies)
        self.calls = []

    def stream(self, **kwargs):
        self.calls.append(kwargs)
        # `tool_choice: none` forbids tool_use SERVER-SIDE — the fake honours that, or the
        # cap test would be proving something the real API never does.
        if kwargs.get('tool_choice') == {'type': 'none'}:
            while self.replies and getattr(self.replies[0], 'stop_reason', '') == 'tool_use':
                self.replies.pop(0)
        reply = self.replies.pop(0) if self.replies else _reply([_text('done')])
        if isinstance(reply, Exception):
            raise reply  # the vendor refused this request, in its own words
        return Stream(reply)


class _FakeAnthropic:
    """Exactly the surface the loop uses: `messages.stream`. No `.beta` — nothing in the
    loop reaches the beta namespace since the connector left, and a fake that carried a
    namespace the code never calls would hide a call growing back
    (`TheFakeIsTheClientsSurfaceTests`, below)."""

    def __init__(self, replies):
        self.messages = _FakeMessages(replies)


class _Base(TestCase):
    def setUp(self):
        User = get_user_model()
        self.user = User.objects.create(username='dev')
        self.project = Project.objects.create(
            name='varic', owner=self.user, github_repo='o/r', harness=builtin_harness('claude')
        )
        Connection.objects.create(
            project=self.project,
            owner=self.user,
            integration='anthropic',
            name='a',
            secret_config={'api_key': 'x'},
        )
        self.gh = Connection.objects.create(
            workspace=self.project.workspace,
            owner=self.user,
            integration='github',
            name='g',
            secret_config={'token': 'ghp_x'},
        )

    def _ctx(self, cfg):
        return NodeContext(node_id='n1', node_type='agent', config=dict(cfg), inputs={})

    def _run(self, cfg, replies, reads=None):
        """Run one AgentExec against a scripted model and a fake connector.

        Returns (outputs, ctx, client, read_calls)."""
        client = _FakeAnthropic(replies)
        read_calls = []

        def read_source(source_id, params, connection=None):
            read_calls.append((source_id, dict(params)))
            if reads is None:
                return 'FILE BODY'
            got = reads(params)
            if isinstance(got, Exception):
                raise got
            return got

        connector = types.SimpleNamespace(
            read_source=read_source,
            client=types.SimpleNamespace(get_pr_meta=lambda repo, n: {'head': {'ref': 'feat/x'}}),
        )
        ctx = self._ctx(cfg)
        exec_ = run_builder.AgentExec(self.project, lambda cid=None: connector)
        with patch('anthropic.Anthropic', return_value=client):
            out = exec_.run(ctx)
        return out, ctx, client, read_calls


class NoToolsUnchangedTests(_Base):
    def test_no_tools_request_carries_no_tools_key(self):
        """A step with no tools makes the SAME single call it always made.

        This is the regression that matters most: most steps select nothing, and if the
        tool-free path grew a `tools=` argument (even an empty list) every existing
        workflow would be sending a different request than the one it was tuned on."""
        out, ctx, client, _ = self._run(
            {'instructions': 'go', 'input': {'value': 1}}, [_reply([_text('plain answer')])]
        )
        self.assertEqual(out['output'], 'plain answer')
        self.assertEqual(len(client.messages.calls), 1)
        self.assertNotIn('tools', client.messages.calls[0])
        self.assertNotIn('tool_choice', client.messages.calls[0])

    def test_empty_tools_config_is_the_no_tools_path(self):
        """`cfg.tools` present but empty must not turn the loop on."""
        _, _, client, _ = self._run({'tools': '[]', 'input': {'value': 1}}, [_reply([_text('ok')])])
        self.assertNotIn('tools', client.messages.calls[0])


class ReadFileTests(_Base):
    def test_read_file_is_offered_and_reaches_the_connector(self):
        """A step selecting `read_file` gets the tool in the request, and the model's
        call lands on the GitHub connector with this project's repo and the model's path.

        There is NO CHECKOUT on this plane — if this ever stopped going through the
        connector, the tool would be reading nothing at all."""
        out, ctx, client, reads = self._run(
            {'tools': json.dumps(['read_file']), 'input': {'value': 1}},
            [
                _reply([_use('t1', 'read_file', path='src/app.py')], stop_reason='tool_use'),
                _reply([_text('I read it')]),
            ],
        )
        self.assertEqual([t['name'] for t in client.messages.calls[0]['tools']], ['read_file'])
        self.assertEqual(reads, [('repo', {'repo': 'o/r', 'path': 'src/app.py', 'ref': None})])
        self.assertEqual(out['output'], 'I read it')
        # the result went BACK to the model as a tool_result, not into the void
        follow_up = client.messages.calls[1]['messages'][-1]
        self.assertEqual(follow_up['role'], 'user')
        self.assertEqual(follow_up['content'][0]['type'], 'tool_result')
        self.assertEqual(follow_up['content'][0]['content'], 'FILE BODY')
        self.assertNotIn('is_error', follow_up['content'][0])

    def test_every_call_lands_on_the_trace(self):
        """A step that read two files and said nothing about it is not auditable."""
        _, ctx, _, _ = self._run(
            {'tools': ['read_file'], 'input': {'value': 1}},
            [
                _reply(
                    [_use('t1', 'read_file', path='a.py'), _use('t2', 'read_file', path='b.py')],
                    stop_reason='tool_use',
                ),
                _reply([_text('ok')]),
            ],
        )
        tools = [e for e in ctx.trace if e['kind'] == 'tool']
        self.assertEqual(
            [(e['tool'], e['path']) for e in tools], [('read_file', 'a.py'), ('read_file', 'b.py')]
        )

    def test_reads_pr_head_ref(self):
        """A reviewing step must read the code it is reviewing.

        The default branch differs from the PR head by exactly the change under review —
        i.e. the only part that matters — so a `pr_number` on the input resolves the head
        ref and every read is pinned to it."""
        _, _, _, reads = self._run(
            {'tools': ['read_file'], 'input': {'repo': 'o/r', 'pr_number': 7}},
            [
                _reply([_use('t1', 'read_file', path='a.py')], stop_reason='tool_use'),
                _reply([_text('ok')]),
            ],
        )
        self.assertEqual(reads[0][1]['ref'], 'feat/x')

    def test_file_content_truncation_is_marked(self):
        """A model reasoning about a file must not mistake the first half for all of it."""
        big = 'x' * (run_builder._TOOL_FILE_LIMIT + 500)
        _, _, client, _ = self._run(
            {'tools': ['read_file'], 'input': {}},
            [
                _reply([_use('t1', 'read_file', path='a.py')], stop_reason='tool_use'),
                _reply([_text('ok')]),
            ],
            reads=lambda p: big,
        )
        sent = client.messages.calls[1]['messages'][-1]['content'][0]['content']
        self.assertIn('truncated 500 chars', sent)


class ToolErrorTests(_Base):
    def test_tool_error_is_a_result_and_the_step_still_completes(self):
        """A tool that raises comes back as an `is_error` tool_result, and the STEP
        SUCCEEDS. Failing the node here would discard everything the step had already
        done because one path was wrong."""
        out, ctx, client, _ = self._run(
            {'tools': ['read_file'], 'input': {}},
            [
                _reply([_use('t1', 'read_file', path='nope.py')], stop_reason='tool_use'),
                _reply([_text('could not find that file')]),
            ],
            reads=lambda p: RuntimeError('404 not found'),
        )
        result = client.messages.calls[1]['messages'][-1]['content'][0]
        self.assertTrue(result['is_error'])
        self.assertIn('404 not found', result['content'])
        self.assertEqual(out['output'], 'could not find that file')
        self.assertFalse(out.get('stub'))
        self.assertTrue(any(e.get('error') for e in ctx.trace if e['kind'] == 'tool'))

    def test_missing_path_reports_keys_not_values(self):
        """A tool argument can hold repo content, and the trace is persisted and rendered.
        A malformed call is reported by its KEYS — never by what was in them."""
        out, ctx, client, reads = self._run(
            {'tools': ['read_file'], 'input': {}},
            [
                _reply(
                    [_use('t1', 'read_file', file='-- a whole diff --')], stop_reason='tool_use'
                ),
                _reply([_text('I need a path')]),
            ],
        )
        self.assertEqual(reads, [])
        bad = [e for e in ctx.trace if e['kind'] == 'tool'][0]
        self.assertEqual(bad['arg_keys'], 'file')
        self.assertNotIn('a whole diff', json.dumps(ctx.trace))
        self.assertTrue(client.messages.calls[1]['messages'][-1]['content'][0]['is_error'])
        self.assertEqual(out['output'], 'I need a path')


class LoopCapTests(_Base):
    def test_cap_is_enforced_and_reported(self):
        """A model that keeps calling a tool hits a ceiling — and the ceiling is on the
        trace. A silently truncated agent looks identical to one that simply finished."""
        cap = run_builder.MAX_TOOL_CALLS_PER_STEP
        replies = [
            _reply([_use(f't{i}', 'read_file', path=f'{i}.py')], stop_reason='tool_use')
            for i in range(cap + 5)
        ]
        replies.append(_reply([_text('answering with what I had')]))
        out, ctx, client, reads = self._run({'tools': ['read_file'], 'input': {}}, replies)
        self.assertEqual(len(reads), cap)
        capped = [e for e in ctx.trace if e['kind'] == 'tools_capped']
        self.assertEqual(len(capped), 1)
        self.assertEqual(capped[0]['cap'], cap)
        self.assertEqual(capped[0]['ran'], cap)
        # the final turn forbids tools, so the step ENDS with a real answer
        self.assertEqual(client.messages.calls[-1]['tool_choice'], {'type': 'none'})
        self.assertEqual(out['output'], 'answering with what I had')


class UnknownToolTests(_Base):
    def test_unknown_tool_id_is_dropped_and_the_step_runs(self):
        """An id this build does not have is DROPPED, never treated as permission for
        anything — and the step still runs, because a graph authored against a newer
        build must not be bricked by one unknown row."""
        out, ctx, client, _ = self._run(
            {'tools': json.dumps(['run_command', 'read_file']), 'input': {}},
            [_reply([_text('fine')])],
        )
        self.assertEqual([t['name'] for t in client.messages.calls[0]['tools']], ['read_file'])
        dropped = [e for e in ctx.trace if e['kind'] == 'tools_dropped'][0]
        self.assertEqual(dropped['ids'], ['run_command'])
        self.assertEqual(out['output'], 'fine')

    def test_only_unknown_tools_is_the_no_tools_path(self):
        """Nothing survives the catalog filter ⇒ the tool-free request, not an empty
        `tools=[]` that would still change every request the model sees."""
        _, ctx, client, _ = self._run(
            {'tools': ['not_a_tool'], 'input': {}}, [_reply([_text('fine')])]
        )
        self.assertNotIn('tools', client.messages.calls[0])
        self.assertTrue([e for e in ctx.trace if e['kind'] == 'tools_dropped'])


class TheFakeIsTheClientsSurfaceTests(SimpleTestCase):
    """The trap this epic was warned about, kept as a rule about how the code is WRITTEN.

    `_FakeAnthropic` once lacked `.beta`, and the tempting repair — production code
    guarding on the attribute — ships a feature that no-ops in production while CI stays
    green, because the fake is the only object that would ever be missing it. The
    namespace is gone now, so the rule inverts: the fake carries EXACTLY what the loop
    calls, a call the loop grows fails loudly against it, and the guard that would let
    such a call pass quietly is refused by a source scan — the only kind of test that can
    fail on a guard, since a guard cannot fail a behaviour test."""

    def test_the_fake_carries_only_what_the_loop_calls(self):
        fake = _FakeAnthropic([])
        self.assertTrue(callable(fake.messages.stream))
        self.assertFalse(hasattr(fake, 'beta'))

    def test_no_production_module_guards_on_a_client_attribute_existing(self):
        here = Path(__file__).parent.parent
        modules = [p for p in here.glob('*.py') if not p.name.startswith('test_')]
        self.assertGreater(len(modules), 10, 'the scan walked nothing')
        for path in modules:
            src = path.read_text(encoding='utf-8')
            for bad in ('hasattr(client', 'getattr(client'):
                self.assertNotIn(
                    bad,
                    src,
                    f'{path.name} guards on a client attribute existing. That ships a '
                    'feature which silently no-ops in production while CI stays green — '
                    'give the test fake the attribute instead.',
                )


def _prefix(call):
    """The rendered `tools` + `system` of one request — what the API hashes for a cache
    read, so what must repeat byte for byte between rounds."""
    return json.dumps({'tools': call.get('tools'), 'system': call['system']}, sort_keys=True)


class PromptCacheTests(_Base):
    """The repeated prefix of a multi-round step is served from cache (R338).

    Every round of a tool loop re-sends the system prompt and the whole tool list. The
    request marks them — the last system block, the last tool definition — and marks the
    growing transcript with the top-level automatic breakpoint, three of the four slots;
    and the prefix bytes are IDENTICAL from round to round, because a marker on a prefix
    that shifts is a write nothing ever reads. Hermetic: the fake records the request;
    the API's answer (`cache_read_input_tokens` > 0 from round two) is the live proof in
    the PR."""

    def _three_rounds(self):
        replies = [
            _reply([_use('t1', 'read_file', path='a.py')], stop_reason='tool_use'),
            _reply([_use('t2', 'read_file', path='b.py')], stop_reason='tool_use'),
            _reply([_text('done')]),
        ]
        _, _, client, _ = self._run({'tools': ['read_file'], 'input': {}}, replies)
        return client.messages.calls

    def test_every_round_after_the_first_repeats_the_same_marked_prefix(self):
        calls = self._three_rounds()
        self.assertEqual(len(calls), 3)
        first = calls[0]
        self.assertEqual(first['system'][-1]['cache_control'], {'type': 'ephemeral'})
        self.assertEqual(first['tools'][-1]['cache_control'], {'type': 'ephemeral'})
        self.assertEqual(first['cache_control'], {'type': 'ephemeral'})
        for later in calls[1:]:
            self.assertEqual(_prefix(later), _prefix(first))
            self.assertEqual(later['cache_control'], {'type': 'ephemeral'})

    def test_at_most_four_breakpoints_ride_in_one_request(self):
        for call in self._three_rounds():
            explicit = json.dumps({'tools': call['tools'], 'system': call['system']}).count(
                '"cache_control"'
            )
            self.assertLessEqual(explicit + 1, 4)  # + the top-level automatic one

    def test_the_capped_round_reads_the_same_prefix(self):
        """`tool_choice: none` changes only the choice: the offer is today's exact list, so
        the closing round still reads the cached tools and system."""
        cap = run_builder.MAX_TOOL_CALLS_PER_STEP
        replies = [
            _reply([_use(f't{i}', 'read_file', path=f'{i}.py')], stop_reason='tool_use')
            for i in range(cap + 1)
        ] + [_reply([_text('done')])]
        _, _, client, _ = self._run({'tools': ['read_file'], 'input': {}}, replies)
        calls = client.messages.calls
        self.assertEqual(calls[-1]['tool_choice'], {'type': 'none'})
        self.assertEqual(_prefix(calls[-1]), _prefix(calls[0]))
        self.assertEqual(calls[-1]['tools'], calls[-2]['tools'])
        # the closing round answers and returns: an automatic breakpoint on its transcript
        # would write the whole conversation at 1.25x for nobody to read
        self.assertNotIn('cache_control', calls[-1])
        self.assertEqual(calls[-1]['system'][-1]['cache_control'], {'type': 'ephemeral'})
        self.assertEqual(calls[-1]['tools'][-1]['cache_control'], {'type': 'ephemeral'})

    def test_the_single_call_marks_its_system_and_nothing_else(self):
        """A tool-free step is one request with a unique tail: the system prompt is a
        marked block (a shaped retry or the next mention re-reads it) and there is no
        automatic breakpoint — that would bill a write on bytes nothing reads back."""
        _, _, client, _ = self._run(
            {'instructions': 'go', 'input': {'value': 1}}, [_reply([_text('plain')])]
        )
        (call,) = client.messages.calls
        self.assertEqual(call['system'][-1]['cache_control'], {'type': 'ephemeral'})
        self.assertNotIn('cache_control', call)
        self.assertNotIn('tools', call)

    def test_skill_bodies_render_in_a_fixed_order(self):
        """Two skills on one step must render the same way on every run — an unordered
        query is a prefix that shifts between runs and never reads."""
        from ..models import Skill

        b = Skill.objects.create(project=self.project, owner=self.user, name='B', body='bb')
        a = Skill.objects.create(project=self.project, owner=self.user, name='A', body='aa')
        for ids in ([a.id, b.id], [b.id, a.id]):
            self.assertEqual(run_builder._skill_bodies(self.project, ids), ['## B\nbb', '## A\naa'])
