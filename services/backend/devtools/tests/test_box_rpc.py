"""Asking a box a question: `box_rpc.call` -> Redis -> boxlink's socket -> the box, and back.

The box here is the test itself, holding a real WebSocket to the real boxlink app; only Redis
is faked (one in-memory store behind both the sync caller and the async bridge), because no
gate boots a Redis. What is asserted is what a caller lives with:

  * a call returns the box's answer;
  * a call to a box with no channel fails in under a second, with a sentence;
  * a revoked token is refused (4401), a switched-off box told so (4403), and an older
    connection from the same box is superseded (4409);
  * the 9th concurrent call gets `busy` at once instead of a hang;
  * a request that waited out its deadline is dropped, never executed late.

TransactionTestCase, not TestCase: boxlink looks the token up on its own thread, which cannot
see a TestCase's uncommitted rows.

Run:
    infra/scripts/backend_tests.sh devtools.tests.test_box_rpc
"""

import asyncio
import json
import os
import threading
import time
from collections import defaultdict, deque

import django

os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'config.settings')
django.setup()

from django.contrib.auth.models import User
from django.test import TransactionTestCase
from starlette.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

from boxlink import app as boxlink
from boxlink import bridge_async as bridge
from devtools import box_rpc
from devtools.boxes import rotate
from devtools.factories import mint_host, mkproject
from devtools.models import HostWork, Project, WorkerHost


class FakeRedis:
    """Lists with a blocking pop, and keys. Enough of Redis for the bridge, nothing more."""

    def __init__(self):
        self.lists, self.keys, self.cv = defaultdict(deque), {}, threading.Condition()

    @staticmethod
    def _b(v):
        return v if isinstance(v, bytes) else str(v).encode()

    def rpush(self, key, value):
        with self.cv:
            self.lists[key].append(self._b(value))
            self.cv.notify_all()

    def lpush(self, key, *values):
        with self.cv:
            self.lists[key].extendleft(self._b(v) for v in values)
            self.cv.notify_all()

    def blpop(self, keys, timeout):
        end = time.monotonic() + timeout
        with self.cv:
            while True:
                for key in keys:
                    if self.lists[key]:
                        return key.encode(), self.lists[key].popleft()
                left = end - time.monotonic()
                if left <= 0:
                    return None
                self.cv.wait(min(left, 0.05))

    def lpop(self, key, count):
        with self.cv:
            out = [self.lists[key].popleft() for _ in range(min(count, len(self.lists[key])))]
            return out or None

    def expire(self, key, seconds):
        return True

    def set(self, key, value, ex=None):
        self.keys[key] = self._b(value)

    def get(self, key):
        return self.keys.get(key)

    def exists(self, key):
        return int(key in self.keys)


class AsyncFake:
    def __init__(self, sync):
        self.sync = sync

    def __getattr__(self, name):
        fn = getattr(self.sync, name)

        async def call(*args, **kw):
            return await asyncio.to_thread(fn, *args, **kw)

        return call


class BoxRpcTestCase(TransactionTestCase):
    def setUp(self):
        self.redis = FakeRedis()
        box_rpc._client, bridge._client = self.redis, AsyncFake(self.redis)
        bridge._live.clear()
        self.addCleanup(setattr, box_rpc, '_client', None)
        self.addCleanup(setattr, bridge, '_client', None)
        self.pump, boxlink.PUMP_HOLD_S = boxlink.PUMP_HOLD_S, 0.2
        self.addCleanup(setattr, boxlink, 'PUMP_HOLD_S', self.pump)
        # The row stores only a hash since 0128; the bearer exists in clear only as minted.
        self.host, self.bearer = mint_host(None, name='hetzner-1')
        self.http = TestClient(boxlink.app)

    def connect(self, token=None):
        auth = {'Authorization': f'Bearer {token or self.bearer}'}
        return self.http.websocket_connect('/box/ws/', headers=auth)

    def wait_online(self):
        end = time.monotonic() + 3
        while not box_rpc.is_online(self.host) and time.monotonic() < end:
            time.sleep(0.01)
        self.assertTrue(box_rpc.is_online(self.host))

    def call_in_background(self, op='read', timeout=5.0):
        out = {}

        def run():
            try:
                out['reply'] = box_rpc.call(self.host.id, op, {'project_id': 7}, timeout)
            except box_rpc.BoxError as exc:
                out['error'] = exc

        thread = threading.Thread(target=run)
        thread.start()
        return thread, out

    def test_a_call_returns_the_box_answer(self):
        with self.connect() as ws:
            self.wait_online()
            thread, out = self.call_in_background()
            req = ws.receive_json()
            self.assertEqual((req['t'], req['op'], req['args']), ('req', 'read', {'project_id': 7}))
            self.assertTrue(0 < req['deadline_ms'] <= 5000)
            ws.send_json({'t': 'res', 'id': req['id'], 'ok': True, 'data': {'text': 'hi'}})
            thread.join(5)
        self.assertEqual(out['reply'], {'ok': True, 'data': {'text': 'hi'}})

    def test_a_box_with_no_channel_fails_fast_with_a_reason(self):
        started = time.monotonic()
        with self.assertRaises(box_rpc.BoxOffline) as caught:
            box_rpc.call(self.host.id, 'read', {'project_id': 7}, timeout=8)
        self.assertLess(time.monotonic() - started, 1.0)
        self.assertIn('not connected', str(caught.exception))

    def test_a_revoked_token_is_refused(self):
        old = self.bearer
        rotate(self.host)  # a new token replaces it; the old one is refused on the channel
        with self.connect(old) as ws, self.assertRaises(WebSocketDisconnect) as closed:
            ws.receive_json()
        self.assertEqual(closed.exception.code, 4401)
        self.assertFalse(box_rpc.is_online(self.host))

    def test_a_switched_off_box_is_told_so(self):
        WorkerHost.objects.filter(pk=self.host.pk).update(enabled=False)
        with self.connect() as ws, self.assertRaises(WebSocketDisconnect) as closed:
            ws.receive_json()
        self.assertEqual(closed.exception.code, 4403)

    def test_a_newer_connection_supersedes_the_older_at_once(self):
        with self.connect() as first:
            self.wait_online()
            with self.connect() as second:
                started = time.monotonic()
                with self.assertRaises(WebSocketDisconnect) as closed:
                    first.receive_json()
                self.assertEqual(closed.exception.code, 4409)
                self.assertLess(time.monotonic() - started, 1.0, '4409 must not wait for a ping')
                thread, out = self.call_in_background()
                req = second.receive_json()
                self.assertEqual(req['t'], 'req', 'the next request must reach the newer socket')
                second.send_json({'t': 'res', 'id': req['id'], 'ok': True, 'data': {}})
                thread.join(5)
        self.assertEqual(out['reply'], {'ok': True, 'data': {}})

    def test_the_ninth_concurrent_call_is_busy_at_once(self):
        with self.connect() as ws:
            self.wait_online()
            calls = [self.call_in_background(timeout=5) for _ in range(9)]
            reqs = [ws.receive_json() for _ in range(bridge.CAP)]
            busy_by = time.monotonic() + 2
            while time.monotonic() < busy_by and not any('error' in o for _, o in calls):
                time.sleep(0.01)
            busy = [o['error'] for _, o in calls if 'error' in o]
            self.assertEqual(len(busy), 1)
            self.assertIsInstance(busy[0], box_rpc.BoxBusy)
            self.assertIn('try again', str(busy[0]))
            for req in reqs:
                ws.send_json({'t': 'res', 'id': req['id'], 'ok': True, 'data': {}})
            for thread, _ in calls:
                thread.join(5)
        self.assertEqual(sum('reply' in o for _, o in calls), bridge.CAP)

    def test_a_request_past_its_deadline_is_dropped_not_executed_late(self):
        stale = {'id': 'e' * 32, 'op': 'sync', 'args': {}, 'deadline': int(time.time() * 1000)}
        self.redis.rpush(box_rpc.REQ.format(self.host.id), json.dumps(stale))
        with self.connect() as ws:
            self.wait_online()
            thread, out = self.call_in_background('head')
            req = ws.receive_json()
            self.assertEqual(req['op'], 'head', 'the expired request must never reach the box')
            ws.send_json({'t': 'res', 'id': req['id'], 'ok': True, 'data': {}})
            thread.join(5)
        self.assertIn('reply', out)

    def test_a_box_saying_it_has_no_copy_of_a_project_is_sent_one(self):
        """Chat reads the box's copy; a box rebuilt under an existing token has none."""
        project = mkproject(owner=User.objects.create(username='o'), name='a', github_repo='o/a')
        WorkerHost.objects.filter(pk=self.host.pk).update(workspace=project.workspace)
        Project.objects.filter(pk=project.pk).update(box=self.host)
        hello = {'t': 'hello', 'protocol': 2, 'projects': [{'id': project.id, 'head': ''}]}
        with self.connect() as ws:
            self.wait_online()
            ws.send_json(hello)
            end = time.monotonic() + 3
            while not HostWork.objects.filter(project=project).exists() and time.monotonic() < end:
                time.sleep(0.02)
        clone = HostWork.objects.get(project=project)
        self.assertEqual((clone.kind, clone.pinned_to_id), ('clone', self.host.id))
