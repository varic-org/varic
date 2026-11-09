from __future__ import annotations

import json
import logging
import random
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import requests
from websockets.exceptions import ConnectionClosed, InvalidHandshake, InvalidStatus
from websockets.sync.client import connect as ws_connect

from . import VERSION, executor
from . import executor_git as g

log = logging.getLogger('varic.host_agent')

PROTOCOL = 1
WORKERS = 8
MAX_BACKOFF_S = 60
ASSIGNED_TTL_S = 60
POLL_HOLD_S = 25
RETRY_SOCKET_S = 600

REVOKED, DISABLED, SUPERSEDED = 4401, 4403, 4409


class Stop(Exception):
    pass


class Fallback(Exception):
    pass


def backoff(n: int, rand=random.uniform) -> float:
    return min(MAX_BACKOFF_S, 2**n) * rand(0.7, 1.3)


class Channel:
    def __init__(self, cfg, client, *, connect=ws_connect, http=None):
        self.cfg = cfg
        self.client = client
        self.connect = connect
        self.http = http or requests.Session()
        self.stopping = threading.Event()
        self.root = executor.ref_root(cfg.workspace_root)
        self.pool = ThreadPoolExecutor(max_workers=WORKERS, thread_name_prefix='boxrpc')
        self._assigned, self._assigned_at = [], 0.0

    @property
    def _headers(self) -> dict:
        return {'Authorization': f'Bearer {self.cfg.token}', 'X-Varic-Agent': VERSION}

    def start(self) -> threading.Thread:
        thread = threading.Thread(target=self.run, name='varic-channel', daemon=True)
        thread.start()
        return thread

    def stop(self):
        self.stopping.set()

    def run(self):
        failures = 0
        while not self.stopping.is_set():
            connected = False
            try:
                try:
                    connected = self._socket()
                except Fallback as exc:
                    log.warning('varic channel: %s; answering over long-poll instead', exc)
                    connected = self._long_poll()
            except Stop:
                self.stop()
                break
            except (OSError, ConnectionClosed, InvalidHandshake) as exc:
                log.warning('varic channel: %s', exc)
            except Exception:
                log.exception('varic channel failed')
            failures = 0 if connected else failures + 1
            self.stopping.wait(backoff(failures))

    def _socket(self) -> bool:
        url = self.cfg.url.rstrip('/').replace('http', 'ws', 1) + '/box/ws/'
        try:
            ws = self.connect(url, additional_headers=self._headers, open_timeout=15)
        except InvalidStatus as exc:
            if exc.response.status_code == 401:
                self._closed(REVOKED)
            if exc.response.status_code >= 500:
                raise
            raise Fallback(f'the socket handshake got HTTP {exc.response.status_code}') from exc
        except InvalidHandshake as exc:
            raise Fallback(f'the socket handshake failed ({exc})') from exc
        log.info('varic channel open (%s)', url)
        with ws:
            send = lambda frame: ws.send(json.dumps(frame))
            try:
                send(self.hello())
                while not self.stopping.is_set():
                    try:
                        frame = json.loads(ws.recv(timeout=1))
                    except TimeoutError:
                        continue
                    if frame.get('t') == 'ping':
                        send({'t': 'pong'})
                    elif frame.get('t') == 'req':
                        self.pool.submit(self._answer, send, frame)
            except ConnectionClosed as exc:
                self._closed(exc.rcvd.code if exc.rcvd else None)
        return True

    def _closed(self, code):
        if code == REVOKED:
            log.error(
                'varic refused this worker channel: its token is not valid for %s any more. '
                'Mint a new one and rewrite /etc/varic-host/host.env.',
                self.cfg.url,
            )
            raise Stop
        if code == SUPERSEDED:
            log.error(
                'Another agent connected with this worker token, so this one is standing down. '
                'Two machines sharing one token is a mistake: give each worker its own.'
            )
            raise Stop
        if code == DISABLED:
            log.info('This worker is switched off in varic; checking back in %ss.', MAX_BACKOFF_S)
            self.stopping.wait(MAX_BACKOFF_S)
        else:
            log.warning('varic channel dropped (code %s); reconnecting', code)

    def _long_poll(self) -> bool:
        base, end, up = self.cfg.url.rstrip('/') + '/box/rpc/', time.monotonic() + RETRY_SOCKET_S, 0
        while not self.stopping.is_set() and time.monotonic() < end:
            res = self.http.post(
                base + 'poll/', headers=self._headers, json={}, timeout=POLL_HOLD_S + 15
            )
            if res.status_code in (401, 403, 409):
                self._closed({401: REVOKED, 403: DISABLED, 409: SUPERSEDED}[res.status_code])
                return bool(up)
            res.raise_for_status()
            up += 1
            for frame in res.json().get('reqs') or []:
                self.pool.submit(self._answer, self._post_reply, frame)
        return bool(up)

    def _post_reply(self, frame: dict):
        url = self.cfg.url.rstrip('/') + '/box/rpc/reply/'
        self.http.post(url, headers=self._headers, json={'results': [frame]}, timeout=30)

    def assigned(self) -> list:
        if time.monotonic() - self._assigned_at > ASSIGNED_TTL_S:
            try:
                rows = (self.client.assignments() or {}).get('projects') or []
                self._assigned = [r['project_id'] for r in rows]
                self._assigned_at = time.monotonic()
            except Exception as exc:
                log.warning('could not read this worker assignments: %s', exc)
        return self._assigned

    def hello(self) -> dict:
        projects = []
        for pid in self.assigned():
            root = Path(self.root(pid))
            try:
                head = g.head(root, 5)['sha'] if root.is_dir() else ''
            except g.GitError:
                head = ''
            projects.append({'id': pid, 'head': head})
        return {'t': 'hello', 'protocol': PROTOCOL, 'ops': list(executor.OPS), 'projects': projects}

    def _answer(self, send, frame: dict):
        rid, left = frame.get('id'), frame.get('deadline_ms')
        if not isinstance(left, int) or left <= 0:
            return
        reply = executor.execute(
            frame.get('op'),
            frame.get('args'),
            root_resolver=self.root,
            assigned=self.assigned(),
            deadline_ms=left,
            request_id=str(rid),
        )
        try:
            send({'t': 'res', 'id': rid, **reply})
        except Exception as exc:
            log.info('could not send the answer to %s: %s', rid, exc)
