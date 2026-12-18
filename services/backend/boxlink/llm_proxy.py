"""The LLM proxy a box job's CLI talks to instead of the vendor (R435).

  POST /llm/anthropic/v1/messages[/count_tokens]    x-api-key: vjt_…
  POST /llm/openai/v1/responses | /v1/chat/completions    Authorization: Bearer vjt_…
  POST /llm/google/v1beta/models/<model>:[stream]generateContent    x-goog-api-key: vjt_…
  POST /llm/endpoint/v1/chat/completions | /v1/messages    either header
  POST /llm/openrouter/v1/chat/completions    Authorization: Bearer vjt_…
  (the table: `llm_routes.ROUTES`)

`endpoint` is the project's own server: the relay dials the address the project stored, with
the key it stored, so the box never learns either. It is judged as the cloud plane judges any
address (public https only, `urlguard`), and dialled at the IP that judgement resolved, so a
DNS answer that changes between the check and the call cannot point it inside.

Anything else under /llm/ is 404: no files, batches or admin surfaces. The token -- a job's
`vjt_…`, or a member's `vmp_…` team pass -- is resolved, the real key swapped in, and the
vendor's bytes streamed back unchanged
while a tap reads the usage out of them for one `LlmProxyUsage` row per call. Bodies are never
logged. On boxlink rather than gunicorn because a stream lasts minutes and three sync workers
would be three jobs.
"""

from __future__ import annotations

import json
import logging
import time
from decimal import Decimal

import anyio
import httpx
from asgiref.sync import sync_to_async
from django.db import close_old_connections
from starlette.responses import JSONResponse, StreamingResponse

from credentials_core import bounded
from devtools import llm_tokens
from llm_core import provider_target
from llm_core.providers import refusal

from . import llm_limits, llm_routes
from .llm_usage import Tap, ceiling, charge

log = logging.getLogger('varic.boxlink.llm')


def allowed(vendor: str, path: str) -> bool:
    return llm_routes.route(vendor, path) is not None


#: Never forwarded: hop-by-hop (RFC 9110 §7.6.1), what httpx sets itself, the job's own
#: credential, and accept-encoding -- replaced by `identity`, because the tap cannot read usage
#: out of gzip (a live Anthropic call compresses whenever asked, and httpx asks by default).
_DROP_REQUEST = {
    'connection',
    'keep-alive',
    'proxy-authenticate',
    'proxy-authorization',
    'te',
    'trailer',
    'transfer-encoding',
    'upgrade',
    'host',
    'content-length',
    'accept-encoding',
    *llm_routes.KEY_HEADERS,
    'cookie',
    'x-real-ip',
    'x-forwarded-for',
    'x-forwarded-proto',
}
#: uvicorn writes its own `date` and `server`; a second copy of each is noise.
_DROP_RESPONSE = _DROP_REQUEST - llm_routes.KEY_HEADERS - {'accept-encoding'} | {
    'date',
    'server',
}

#: One call to a user's server -- a machine nobody at Varic runs -- ends at this many seconds
#: or bytes, whatever it is still sending.
OWN_MAX_S = 30 * 60
OWN_MAX_BYTES = 64 * 1024 * 1024

#: Tests swap the vendor for a stub transport here.
TRANSPORT = None
_http: dict = {}


def _client(direct: bool = False) -> httpx.AsyncClient:
    """`direct`: a user's server -- no environment proxy, which would carry the call around
    the pinned address to somewhere the guard never judged, and no kept-alive connection: one
    project's socket is never handed to the next project's call."""
    if direct not in _http:
        _http[direct] = httpx.AsyncClient(
            transport=TRANSPORT,
            timeout=httpx.Timeout(connect=10, read=600, write=60, pool=None),
            trust_env=not direct,
            limits=httpx.Limits(max_keepalive_connections=0) if direct else httpx.Limits(),
        )
    return _http[direct]


def _refuse(status: int, kind: str, message: str, headers=None) -> JSONResponse:
    # Anthropic's error shape; OpenAI clients read the same `error.message`.
    body = {'type': 'error', 'error': {'type': kind, 'message': message}}
    return JSONResponse(body, status_code=status, headers=headers)


def _job_token(headers) -> str:
    value = headers.get('x-api-key') or headers.get('x-goog-api-key') or ''
    if not value:
        auth = headers.get('authorization') or ''
        value = auth[7:] if auth[:7].lower() == 'bearer ' else ''
    return value.strip()


def _model(body: bytes) -> str:
    try:
        named = json.loads(body).get('model')
    except (ValueError, AttributeError):
        return ''
    return named if isinstance(named, str) else ''


def _ask_usage(vendor: str, path: str, body: bytes) -> bytes:
    """Ask the vendor to report what a call used, so the cap can count it. OpenRouter returns
    `usage.cost` when asked -- the only price for ids the catalog has no row for. A streamed
    Chat Completions call reports no usage at all unless `stream_options.include_usage` is
    set: the tap read 0 tokens and the cap counted the call as free."""
    try:
        sent = json.loads(body)
    except ValueError:
        return body
    if not isinstance(sent, dict):
        return body
    if vendor == 'openrouter':
        sent['usage'] = {'include': True}
    if sent.get('stream') and path.endswith('chat/completions'):
        sent['stream_options'] = {**(sent.get('stream_options') or {}), 'include_usage': True}
    return json.dumps(sent).encode()


def _spent(token) -> Decimal:
    """What the job has spent, a call with no price counted at `ceiling`, its cache reads and
    writes at the cache rates."""
    from django.db.models import Sum

    unpriced = (
        llm_tokens.counted(token)
        .filter(cost_usd__isnull=True)
        .aggregate(
            i=Sum('input_tokens'),
            o=Sum('output_tokens'),
            r=Sum('cache_read_tokens'),
            w=Sum('cache_write_tokens'),
        )
    )
    return llm_tokens.spent(token) + ceiling(*(unpriced[k] or 0 for k in 'iorw'))


def _admit(plain: str, vendor: str, found, model: str = ''):
    """(token, upstream root, key, pin) for a live token, else a refusal. Sync: ORM. `pin` is
    the `(host, ip)` a user's server is dialled at, None for a vendor's fixed address. On a
    user's server the call's `model` must have passed Test server there (D2)."""
    from credentials_core import urlguard
    from devtools import vendor_route
    from devtools.credresolve import model_key
    from llm_core.providers import base

    try:
        token = llm_tokens.resolve(plain)
        if token is None:
            return _refuse(401, 'authentication_error', 'This job token is not valid any more.')
        if token.kind == token.Kind.MEMBER and not _still_member(token):
            return _refuse(401, 'authentication_error', 'You are no longer in this workspace.')
        if vendor not in token.vendors:
            return _refuse(403, 'permission_error', f'This job token does not open {vendor}.')
        if _spent(token) >= token.spend_cap_usd:
            # 403 as ever: a 402 reads as "out of credit" and a 429 is retried. The code is how
            # a worker tells it from a dead key (`llm_core.providers.refusal.SPEND_CAP`).
            cap = f'${token.spend_cap_usd.normalize():f}'
            return _refuse(
                403,
                refusal.SPEND_CAP,
                f'This {"pass reached your daily" if token.kind == token.Kind.MEMBER else "job reached its"}'
                f' Varic spend cap ({cap}), so it stopped. Nothing is wrong with your key.'
                f' ({refusal.SPEND_CAP})',
            )
        where = {} if token.project_id is not None else {'workspace': token.workspace}
        own = provider_target.is_per_project(vendor)
        try:
            # The per-project server override and its SSRF guard, shared with chat.
            if own and not model:
                return _refuse(400, 'invalid_request_error', 'This call names no model.')
            override, key = vendor_route.target(
                token.project, vendor, model=f'endpoint/{model}' if own else '', **where
            )
        except base.VendorRefused as exc:
            return _refuse(400, 'invalid_request_error', str(exc))
        key = key or model_key(vendor, token.project, **where)
        if not key and vendor_route.needs_a_key(vendor):
            return _refuse(
                400,
                'invalid_request_error',
                f'Neither this project nor its workspace has a {vendor} key in Varic.'
                if token.project_id
                else f'This workspace has no {vendor} key in Varic.',
            )
        root, pin = found.root or base._base_url(vendor, override), None
        if own:
            # Varic's own server dials it now, so the cloud rule holds whatever plane the
            # project is on: public https, judged once, dialled at the address judged.
            refused, addresses = urlguard.judge(root, private_ok=False)
            if refused:
                return _refuse(400, 'invalid_request_error', refused)
            pin = urlguard.pin_for(root, addresses)
        return token, root, key or '', pin
    finally:
        close_old_connections()


def _who(token) -> str:
    """What a refusal names: a member's pass, a job's project, else its workspace."""
    if token.kind == token.Kind.MEMBER:
        return 'pass'
    return 'project' if token.project_id is not None else 'workspace'


def _still_member(token) -> bool:
    """Checked per call, never cached: leaving a workspace stops its team keys at once."""
    from devtools.models import WorkspaceMembership

    return WorkspaceMembership.objects.filter(
        workspace_id=token.workspace_id,
        user_id=token.user_id,
        status=WorkspaceMembership.Status.ACTIVE,
    ).exists()


def _record(token, **fields):
    try:
        llm_tokens.record(token, **fields)
    finally:
        close_old_connections()


async def proxy(request):
    vendor, path = request.path_params['vendor'], request.path_params['path']
    found = llm_routes.route(vendor, path)
    if found is None:
        return _refuse(404, 'not_found_error', 'Not a path this proxy serves.')
    body = await request.body()
    if vendor in ('openrouter', 'openai'):
        body = _ask_usage(vendor, path, body)
    admitted = await sync_to_async(_admit)(_job_token(request.headers), vendor, found, _model(body))
    if isinstance(admitted, JSONResponse):
        return admitted
    token, root, key, pin = admitted

    wait = await llm_limits.take(llm_tokens.bucket_key(token))
    if wait:
        return _refuse(
            429,
            'rate_limit_error',
            f'Too many model calls for this {_who(token)}.',
            {'retry-after': str(wait)},
        )
    member = token.kind == token.Kind.MEMBER
    cap = llm_limits.STREAMS_PER_MEMBER if member else llm_limits.STREAMS_PER_TOKEN
    # A member's live passes share one count: the cap is checked at admission, so every open
    # stream is spend the cap has not seen yet.
    slot = llm_tokens.bucket_key(token) if member else token.id
    lease = await llm_limits.open_stream(slot, cap)
    if lease is None:
        return _refuse(
            429, 'rate_limit_error', 'Too many open model calls for this job.', {'retry-after': '5'}
        )

    headers = {k: v for k, v in request.headers.items() if k.lower() not in _DROP_REQUEST}
    headers['accept-encoding'] = 'identity'
    own = provider_target.is_per_project(vendor)
    headers.update(llm_routes.auth_headers(found, key))
    url, extensions = f'{root}/{llm_routes.upstream_path(found, path)}', {}
    if pin is not None:
        with bounded.pinned(*pin):
            url, headers, extensions = bounded.dial(url, headers)
    client = _client(direct=own)
    started = time.monotonic()
    try:
        upstream = await client.send(
            client.build_request(
                'POST',
                url,
                # A user's server gets the path Varic allows and nothing the box appended.
                params=None if own else llm_routes.query(found, request.url.query),
                headers=headers,
                content=body,
                extensions=extensions,
            ),
            stream=True,
        )
    except httpx.HTTPError as exc:
        await llm_limits.close_stream(slot, lease)
        log.warning('llm proxy: %s unreachable for project=%s: %r', vendor, token.project_id, exc)
        return _refuse(502, 'api_error', f'Varic could not reach {vendor}.')

    if own and 300 <= upstream.status_code < 400:
        # Never followed, never passed on: the box would learn where the server points.
        await upstream.aclose()
        await llm_limits.close_stream(slot, lease)
        return _refuse(502, 'api_error', 'Your server answered with a redirect.')

    tap = Tap(upstream.headers.get('content-type', ''))

    async def relay():
        sent, ends, whole = 0, started + OWN_MAX_S, False
        try:
            async for chunk in upstream.aiter_raw():
                sent += len(chunk)
                if own and (sent > OWN_MAX_BYTES or time.monotonic() > ends):
                    log.warning('llm proxy: cut a call to the server of project=%s at %s bytes',
                                token.project_id, sent)  # fmt: skip
                    break
                tap.feed(chunk)
                yield chunk
            else:
                whole = True
        finally:
            with anyio.CancelScope(shield=True):
                await upstream.aclose()
                await llm_limits.close_stream(slot, lease)
                ms = int((time.monotonic() - started) * 1000)
                usage = tap.usage()
                await sync_to_async(_record)(
                    token,
                    vendor=vendor,
                    path=path,
                    status=upstream.status_code,
                    cost_usd=Decimal(0)
                    if own
                    else charge(path, usage, tap.cost, body, sent, whole, upstream.status_code),
                    ms=ms,
                    **usage,
                )
                log.info(
                    'llm proxy: project=%s work=%s member=%s %s/%s %s model=%s in=%s out=%s %sms',
                    token.project_id,
                    token.host_work_id,
                    token.user_id if member else None,
                    vendor,
                    path,
                    upstream.status_code,
                    usage['model'],
                    usage['input_tokens'],
                    usage['output_tokens'],
                    ms,
                )

    passed = {k: v for k, v in upstream.headers.items() if k.lower() not in _DROP_RESPONSE}
    return StreamingResponse(relay(), status_code=upstream.status_code, headers=passed)
