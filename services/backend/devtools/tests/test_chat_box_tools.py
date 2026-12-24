"""Chat reads the project's code from its box (PR12).

DB-GATED: Django TestCases needing the Postgres `db` host.
Run: infra/scripts/backend_tests.sh devtools.tests.test_chat_box_tools

The box is a thread standing where boxlink + the host agent stand: it holds the live key,
pops requests off `boxrpc:req:{box}` and answers each with the REAL `host_agent.executor`
against a real git checkout, pushing the reply onto `boxrpc:res:{id}`. Redis is the in-memory
fake `test_box_rpc` uses. The model is faked; its final answer quotes the tool result it was
handed, so "the answer quotes the file" proves the file came from the box.

Pinned:
  * a read_file answer comes from the box and reaches the answer;
  * the system prompt's tree is the box's, fetched once per head -- a second turn on the same
    commit asks only `head`;
  * sibling read calls in one round travel as ONE `batch` request;
  * the Anthropic streaming path reads through the same reader.
"""

import json
import os
import shutil
import subprocess
import tempfile
import threading
from pathlib import Path
from unittest.mock import patch

from django.core.cache import cache
from django.utils import timezone

from host_agent import executor
from llm_core.providers.vendor_tools import RoundResult

from .. import box_rpc
from ..factories import attach_box, vendor_model
from . import test_box_rpc as rpc
from .test_chat_vendor_rounds import _Base

SECRET = 'PRICE_CAP = 4217  # set by finance'


def _git(cwd, *args):
    env = {**os.environ, 'GIT_CONFIG_GLOBAL': '/dev/null', 'GIT_CONFIG_NOSYSTEM': '1'}
    subprocess.run(
        ['git', '-c', 'user.name=t', '-c', 'user.email=t@t', *args],
        cwd=cwd,
        env=env,
        check=True,
        capture_output=True,
    )


class FakeBox:
    """boxlink's pump and the agent's executor, in one thread over the fake Redis."""

    def __init__(self, redis, box_id, workspace, project_id):
        self.redis, self.box_id, self.project_id = redis, box_id, project_id
        self.root = executor.ref_root(workspace)
        self.ops, self.stop = [], threading.Event()
        redis.set(box_rpc.LIVE.format(box_id), 'conn-1', ex=45)
        self.thread = threading.Thread(target=self._run, daemon=True)
        self.thread.start()

    def _run(self):
        while not self.stop.is_set():
            got = self.redis.blpop([box_rpc.REQ.format(self.box_id)], timeout=0.05)
            if got is None:
                continue
            req = json.loads(got[1])
            self.ops.append(req['op'])
            reply = executor.execute(
                req['op'],
                req['args'],
                root_resolver=self.root,
                assigned=[self.project_id],
                request_id=req['id'],
            )
            self.redis.rpush(box_rpc.RES.format(req['id']), json.dumps(reply))

    def close(self):
        self.stop.set()
        self.thread.join(2)


def _reads(*paths):
    return RoundResult(
        'let me look',
        [{'id': f't{i}', 'name': 'read_file', 'input': {'path': p}} for i, p in enumerate(paths)],
        'tool_use',
        'gpt-6.1-terra',
        100,
        10,
    )


def _quote_last_results(*args, **kwargs):
    """The model's final round: quote every tool result it was handed."""
    results = [
        str(b.get('content', ''))
        for m in args[3]
        if isinstance(m.get('content'), list)
        for b in m['content']
        if isinstance(b, dict) and b.get('type') == 'tool_result'
    ]
    return RoundResult(
        'The code says: ' + ' | '.join(results), [], 'end_turn', 'gpt-6.1-terra', 1, 1
    )


def _script(rounds):
    queue = list(rounds)
    return lambda *a, **kw: queue.pop(0) if queue else _quote_last_results(*a, **kw)


class _OnTheBox(_Base):
    def setUp(self):
        super().setUp()
        self._add_openai_key()
        cache.clear()
        self.redis = rpc.FakeRedis()
        box_rpc._client = self.redis
        self.addCleanup(setattr, box_rpc, '_client', None)
        box = attach_box(self.project, name='ci-box-1', last_seen_at=timezone.now())
        self.ws = tempfile.mkdtemp(prefix='box-ws-')
        self.addCleanup(shutil.rmtree, self.ws, ignore_errors=True)
        ref = Path(self.ws, 'projects', str(self.project.id), 'ref')
        (ref / 'app').mkdir(parents=True)
        (ref / 'app' / 'pricing.py').write_text(SECRET + '\n')
        (ref / 'app' / 'limits.py').write_text('MAX_SEATS = 12\n')
        _git(ref, 'init', '-q', '-b', 'main')
        _git(ref, 'add', '-A')
        _git(ref, 'commit', '-q', '-m', 'first')
        self.box = FakeBox(self.redis, box.id, self.ws, self.project.id)
        self.addCleanup(self.box.close)

    def _turn(self, *rounds):
        with (
            patch(
                'llm_core.providers.vendor_tools.tool_round',
                side_effect=_script(rounds),
            ) as round_,
        ):
            resp = self._post({'message': 'what is the price cap?'})
        self.assertEqual(resp.status_code, 200, getattr(resp, 'consumed_body', b'')[:300])
        answer = ''.join(f.get('delta', '') for f in self._frames(resp))
        return answer, round_


class ChatReadsTheBox(_OnTheBox):
    def test_the_answer_quotes_the_file_the_box_read(self):
        answer, _round = self._turn(_reads('app/pricing.py'))
        self.assertIn(SECRET, answer)

    def test_the_tree_is_the_boxs_and_is_fetched_once_per_head(self):
        _answer, round_ = self._turn(_reads('app/pricing.py'))
        self.assertIn('pricing.py', round_.call_args_list[0].kwargs['system'])
        # `head` once; the architecture doc is read beside the tree and cached on the
        # same head, so a second turn asks for neither.
        self.assertEqual(self.box.ops, ['head', 'read', 'tree', 'read'])
        self.box.ops.clear()
        self._turn(_reads('app/pricing.py'))
        self.assertEqual(self.box.ops, ['head', 'read'])

    def test_sibling_reads_in_one_round_travel_as_one_batch(self):
        answer, _round = self._turn(_reads('app/pricing.py', 'app/limits.py'))
        self.assertEqual(self.box.ops, ['head', 'read', 'tree', 'batch'])
        self.assertIn(SECRET, answer)
        self.assertIn('MAX_SEATS = 12', answer)

    def test_a_path_out_of_the_checkout_is_the_boxs_refusal_not_a_file(self):
        answer, _round = self._turn(_reads('../../../../etc/passwd'))
        self.assertIn("outside this project's code", answer)
        self.assertNotIn('root:', answer)


class _ToolUse:
    type = 'tool_use'

    def __init__(self, id, name, input):
        self.id, self.name, self.input = id, name, input


class _Usage:
    input_tokens = output_tokens = 1


class _Stream:
    def __init__(self, blocks, text, stop):
        self.content, self.text_stream, self.stop_reason = blocks, [text], stop
        self.usage = _Usage()

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def get_final_message(self):
        return self


class _Messages:
    """Round 1 asks for two files; round 2 quotes what came back."""

    def __init__(self):
        self.calls = 0

    def stream(self, **kw):
        self.calls += 1
        if self.calls == 1:
            reads = [
                _ToolUse(f't{i}', 'read_file', {'path': p})
                for i, p in enumerate(('app/pricing.py', 'app/limits.py'))
            ]
            return _Stream(reads, 'let me look', 'tool_use')
        results = [
            b['content'] for b in kw['messages'][-1]['content'] if b.get('type') == 'tool_result'
        ]
        return _Stream([], 'The code says: ' + ' | '.join(results), 'end_turn')


class TheAnthropicPathReadsTheBoxToo(_OnTheBox):
    def test_the_streamed_answer_quotes_both_files_from_one_batch(self):
        self.project.provider_pin = ''
        self.project.model = vendor_model('anthropic')
        self.project.save(update_fields=['provider_pin', 'model'])
        client = type('C', (), {'messages': _Messages()})()
        with (
            patch('devtools.api._resolve_anthropic_key', return_value='test-key'),
            patch('llm_core.vendor_http.anthropic_client', return_value=client),
        ):
            resp = self._post({'message': 'what is the price cap?'})
        self.assertEqual(resp.status_code, 200, getattr(resp, 'consumed_body', b'')[:300])
        answer = ''.join(f.get('delta', '') for f in self._frames(resp))
        self.assertIn(SECRET, answer)
        self.assertIn('MAX_SEATS = 12', answer)
        self.assertEqual(self.box.ops, ['head', 'read', 'tree', 'batch'])
