"""The owned MCP client, as a vendor-neutral sources runtime.

`build(sources, caps, emit)` dials every source the resolver offered — all at once, on
one event-loop thread per step — drops each one that fails its handshake with the
session's own reason, lists and namespaces its tools, emits `sources`, and returns the
`SourcesRuntime` a loop wraps in a `Composite`. Every loop on every plane consumes that
one object; nothing in here knows a vendor or a host.
"""

import asyncio
import time
import weakref

from .runtime import Budget, Composite, Server, SourcesRuntime, caps, source_line

__all__ = [
    'Budget',
    'Composite',
    'Server',
    'SourcesRuntime',
    'build',
    'caps',
    'source_line',
]


def _dial(source, loop):
    from .loop_thread import SyncSession
    from .mcp_sdk import McpSession

    launch = None
    if source.get('transport') == 'hosted':
        # The ONE place a hosted source becomes a command: its provider file builds it.
        from integrations.hosted import launch_for

        launch = launch_for(source)
    session = McpSession(
        source['name'],
        source.get('url'),
        auth=source.get('auth'),
        transport=source.get('transport') or 'http',
        pin=source.get('pin'),
        launch=launch,
    )
    return SyncSession(session, loop)


def build(
    sources,
    caps,
    emit,
    not_reached=(),
    dial=_dial,
    read_only=False,
    builtin=(),
    withhold=None,
    mark=None,
    limits=False,
    asked=False,
):
    """Dial, drop-alone, list, namespace, report. `caps` is `runtime.caps(config)`.

    The budget's clock starts BEFORE the dial (the minute ceiling watches the wall), and
    the dial's own duration is charged as busy time, so `sources_used.seconds` is the
    step's whole source cost, handshakes included — and nothing else. Handshakes run concurrently: a step with
    three sources waits for the slowest, not the sum. `not_reached` is the resolver's
    list; the emitted `sources` event carries it merged with the handshake drops. The
    runtime's own `unreached()` holds only what IT learned (handshake + mid-step), and the
    step merges the two again for `with_facts` on the way out.

    A runtime nobody closes still releases its loop thread: `weakref.finalize` closes it
    when the runtime is collected, and no thread is started at all for a step with no
    sources.

    `read_only=True` is CHAT's build (D1(iii)): the runtime withholds every tool its
    server marked destructive. A workflow step never passes it and is offered each server
    whole. An agent's source passes its own `withhold`, `mark` and `limits` with it (`SourcesRuntime`).

    `builtin` is CHAT's too: ready `Server`s that are not dialled — the connected GitHub
    account — listed first and offered, counted and reported like any other. A workflow step
    never passes it.

    `asked`: a person approved THIS call's change (an agent's `source_change`), so a server's
    `vet` may let a read-only surface's call write (`SourcesRuntime`).
    """
    from .loop_thread import LoopThread
    from .mcp_sdk import HANDSHAKE_SECONDS, SourceDown, SourceLimited

    call_cap, seconds_cap, call_timeout = caps
    budget = Budget(call_cap, seconds_cap)
    builtin = list(builtin)
    if not sources:
        emit(
            {
                'kind': 'sources',
                'used': [s.name for s in builtin],
                'not_reached': list(not_reached),
            }
        )
        return SourcesRuntime(
            builtin,
            budget,
            call_timeout,
            emit,
            read_only=read_only,
            withhold=withhold,
            mark=mark,
            limits=limits,
            asked=asked,
        )

    loop = LoopThread()
    sessions = [dial(source, loop) for source in sources]
    bound = 2 * HANDSHAKE_SECONDS + 1  # open + one tools/list, each with its own 20 s

    async def opened(sync):
        await sync.session.open()
        return await sync.session.list_tools()

    async def handshake(sync):
        try:
            return await asyncio.wait_for(opened(sync), bound)
        except SourceDown as exc:
            return exc
        except (TimeoutError, asyncio.TimeoutError):  # distinct classes on 3.10
            return SourceDown(f'did not answer within {bound:g} s')
        except Exception as exc:  # noqa: BLE001 — a drop reason, never a crashed step
            return SourceDown(f'failed: {type(exc).__name__}: {str(exc)[:120]}')

    async def dial_all():
        return await asyncio.gather(*(handshake(s) for s in sessions))

    dialled = time.monotonic()
    try:
        results = loop.run(dial_all(), bound + HANDSHAKE_SECONDS)
    except TimeoutError as exc:
        results = [SourceDown(str(exc))] * len(sessions)
    # The handshakes are source cost too: `sources_used.seconds` is busy time (the
    # calls' own durations, the model's thinking excluded) and the dial is part of it.
    budget.spent(time.monotonic() - dialled)

    servers, dropped = builtin, []
    for source, session, result in zip(sources, sessions, results, strict=True):
        if isinstance(result, SourceDown):
            row = {'name': source['name'], 'reason': str(result)}
            if limits and isinstance(result, SourceLimited):  # a 429 at the handshake: not gone
                row |= {'limited': True, 'retry_after': result.retry_after}
            dropped.append(row)
            session.close()
            continue
        description = source_line(source, getattr(session.session, 'instructions', ''))
        launch = getattr(session.session, 'launch', None)
        if launch is not None:  # a server Varic runs: what the model must know to use it
            description = f'{description}. {launch.note}'
        vet = getattr(launch, 'vet', None)
        engine = getattr(getattr(launch, 'hosted', None), 'name', '')
        servers.append(
            Server(
                source['name'],
                session,
                result,
                description=description,
                vet=vet,
                engine=engine,
                id=source.get('id'),
            )  # fmt: skip
        )
    runtime = SourcesRuntime(
        servers,
        budget,
        call_timeout,
        emit,
        unreached=dropped,
        on_close=loop.close,
        read_only=read_only,
        withhold=withhold,
        mark=mark,
        limits=limits,
        asked=asked,
    )
    weakref.finalize(runtime, loop.close)
    emit(
        {
            'kind': 'sources',
            'used': [s.name for s in servers],
            'not_reached': [*not_reached, *dropped],
        }
    )
    return runtime
