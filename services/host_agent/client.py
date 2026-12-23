from __future__ import annotations

import logging
import os
import time

import requests

log = logging.getLogger('varic.host_agent')

IDLE = None

TIMEOUT_S = 60
#: An agent's tool may dial one of its sources and wait for it: under nginx's 120 s on `/api/`.
AGENT_TOOL_TIMEOUT_S = 110

BACKOFF_S = (2, 5, 15, 30, 60)


def note_contact(status: int) -> None:
    where = (os.environ.get('RUNTIME_DIRECTORY') or '').split(':')[0]
    if not where:
        return
    try:
        tmp = os.path.join(where, f'.last-contact.{os.getpid()}')
        with open(tmp, 'w') as fh:
            fh.write(f'{int(time.time())} {status}\n')
        os.replace(tmp, os.path.join(where, 'last-contact'))
    except OSError:
        pass


class Refused(RuntimeError):
    def __init__(self, status: int, detail: str):
        flat = ' '.join(str(detail).split())
        if '<html' in flat.lower() or len(flat) > 200:
            flat = flat[:200] + '…'
        super().__init__(f'{status}: {flat}')
        self.status = status
        self.detail = detail


class Client:
    def __init__(self, cfg, session=None):
        self.cfg = cfg
        self.http = session or requests.Session()

    def _call(self, method: str, path: str, timeout=TIMEOUT_S, **kw):
        res = self.http.request(
            method,
            f'{self.cfg.base}{path}',
            headers={'Authorization': f'Bearer {self.cfg.token}'},
            timeout=timeout,
            **kw,
        )
        note_contact(res.status_code)
        if res.status_code == 204:
            return IDLE
        if res.status_code >= 400:
            detail = ''
            try:
                detail = str(res.json().get('detail') or res.text)
            except ValueError:
                detail = res.text[:300]
            if res.status_code == 404:
                log.error(
                    'This varic (%s) does not serve workers. It is older than the '
                    'release that added them, or the URL points somewhere else. Nothing is '
                    'wrong with this machine.',
                    self.cfg.url,
                )
            if res.status_code in (401, 403):
                log.error(
                    'varic refused this worker (%s). Its token is not valid for %s any more; '
                    'mint a new one in Settings -> Workers and rewrite '
                    '/etc/varic-host/host.env.',
                    res.status_code,
                    self.cfg.url,
                )
            raise Refused(res.status_code, detail)
        return res.json() if res.content else {}

    def with_retry(self, fn, *, what: str):
        for attempt, wait in enumerate((*BACKOFF_S, BACKOFF_S[-1]), start=1):
            try:
                return fn()
            except Refused:
                raise
            except requests.RequestException as exc:
                log.warning('%s failed (%s); retrying in %ss', what, exc, wait)
                if attempt > len(BACKOFF_S):
                    raise
                time.sleep(wait)
        return None

    def observed(self, payload: dict) -> dict:
        return self._call('POST', '/host/observed/', json=payload)

    def assignments(self) -> dict:
        return self._call('GET', '/host/assignments/')

    def next_work(self, kinds) -> dict | None:
        """`caps`: this agent runs work with no project (agent_unit._workdir's scratch folder)."""
        params = {'kinds': ','.join(kinds), 'protocol': 2, 'caps': 'projectless'}
        return self._call('GET', '/host/next-work/', params=params)

    def credential(self, work_id: int) -> dict:
        return self._call('GET', f'/host/work/{work_id}/credential/')

    def runner_token(self, work_id: int) -> dict:
        return self._call('GET', f'/host/work/{work_id}/runner-token/')

    def agent_turn(self, work_id: int) -> dict:
        return self._call('GET', f'/host/work/{work_id}/agent/')

    def scan(self, work_id: int) -> dict:
        return self._call('GET', f'/host/work/{work_id}/scan/')

    def agent_decide(self, work_id: int, tool: str, text: str) -> dict:
        return self._call(
            'POST', f'/host/work/{work_id}/agent/decide/', json={'tool': tool, 'text': text}
        )

    def agent_tool(self, work_id: int, tool: str, args: dict) -> dict:
        return self._call(
            'POST', f'/host/work/{work_id}/agent/tools/', json={'tool': tool, 'input': args},
            timeout=AGENT_TOOL_TIMEOUT_S,
        )  # fmt: skip

    def progress(
        self,
        work_id: int,
        *,
        seq: int,
        frames,
        phase: str = '',
        alive: bool = True,
        inbox_ack: int = 0,
        checkpoint: dict | None = None,
        secrets: dict | None = None,
        status: dict | None = None,
    ) -> dict:
        body = {'seq': seq, 'frames': list(frames), 'phase': phase, 'alive': alive}
        if status:
            body['status'] = status
        if inbox_ack:
            body['inbox_ack'] = inbox_ack
        if checkpoint:
            body['checkpoint'] = checkpoint
        if secrets:
            body['secrets'] = secrets
        return self._call('POST', f'/host/work/{work_id}/progress/', json=body)

    def result(self, work_id: int, payload: dict) -> dict:
        return self._call('POST', f'/host/work/{work_id}/result/', json=payload)
