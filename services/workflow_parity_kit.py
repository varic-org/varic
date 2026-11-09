"""The parity harness's toolkit: stub nodes, the `Case` shape and its helpers.

Split out of workflow_parity_cases.py (file-size ratchet). Like that module this one
imports NOTHING plane-specific — no Django, no orchestrator, no engine — so the same
objects serve both runners. Everything here is re-exported from workflow_parity_cases,
which stays the single import both planes name.
"""

import contextlib
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any
from unittest import mock

from integrations.database import LiveDatabaseBackend, _fakes, mysql, postgres

# The placeholder a case puts in a node's `skills`; each runner replaces it with the id
# of a skill it created on its own plane declaring `case.skill_returns`.
SKILL = '<the case skill>'


# ── shared stub nodes ─────────────────────────────────────────────────────────
# Deliberately plane-neutral: they touch only `ctx.config`, which both NodeContexts
# expose identically. If a stub needed a plane's import, the behaviour it tests would be
# the plane's, not the engine's.


class _Emit:
    """A fixed source of data — how a case pins exactly what flows downstream."""

    def run(self, ctx):
        return {'value': ctx.config.get('value')}


class _Echo:
    """Records the `input` it was handed, verbatim, so a case can see what the engine
    decided to hand it (one predecessor's output, a fan-in dict, or one list item)."""

    def run(self, ctx):
        return {'got': ctx.config.get('input')}


class _Judge:
    """Returns the verdict its config names — a stand-in for a step that JUDGES what it
    was given (a refuter downgrading a severity) rather than replacing it."""

    def run(self, ctx):
        return dict(ctx.config.get('verdict') or {})


class _Route:
    """Selects SEVERAL branch labels at once, the way the comment-fix classify step does —
    so a case can draw the graph that step actually draws: many LABELLED edges out of ONE
    source into ONE target."""

    def run(self, ctx):
        return {
            'branches': list(ctx.config.get('branches') or []),
            'value': ctx.config.get('value'),
        }


class _Boom:
    """Fails for exactly one item and doubles the rest — so a case can tell "the run
    survived and carried the error" apart from "the run died"."""

    def run(self, ctx):
        item = ctx.config.get('input')
        if item == ctx.config.get('boom_on'):
            raise RuntimeError(f'kaboom on {item}')
        return {'doubled': item * 2}


STUB_NODES = {
    'emit': _Emit(),
    'echo': _Echo(),
    'judge': _Judge(),
    'boom': _Boom(),
    'route': _Route(),
}


# ── the database seam ─────────────────────────────────────────────────────────
# `query` and `dest` are REAL executors on both planes (integrations.database.nodes, wrapped
# by each plane's adapter), and the backend they reach through the kit's resolver is the REAL
# `LiveDatabaseBackend` over the REAL engine files — what a case swaps out is the wire: each
# engine's driver, faked (`integrations.database._fakes`). So a case proves that the executor,
# the dispatch on `public_config['engine']` and the engine file agree across planes, and never
# touches a socket. Plane-neutral like the stubs.

DATABASE_ROWS = [{'id': 1, 'name': 'stuck-a'}, {'id': 2, 'name': 'stuck-b'}]  # connection 1
# Connection 2's rows differ ON PURPOSE: the rows a case gets back say which engine file ran.
MYSQL_ROWS = [{'id': 3, 'name': 'stuck-c'}]
UNKNOWN_ENGINE = 'oracle'
_CONNECTIONS = {
    '1': {'engine': 'postgres', 'host': 'db.example', 'port': '5432', 'database': 'app'},
    '2': {'engine': 'mysql', 'host': 'db.example', 'port': '3306', 'database': 'app'},
    '3': {'engine': UNKNOWN_ENGINE, 'host': 'db.example'},
}


class _OverFakeDrivers:
    """The real backend, both engines' drivers swapped for fakes around each call — the
    executor calls only these two, so the patch never outlives them."""

    def __init__(self, backend):
        self.backend = backend

    def _patched(self):
        stack = contextlib.ExitStack()
        pg = _fakes.FakePostgres(
            _fakes.Conn(_fakes.Cursor(DATABASE_ROWS, rowcount=len(DATABASE_ROWS)))
        )
        my = _fakes.FakeMySQL(_fakes.Conn(_fakes.Cursor(MYSQL_ROWS, rowcount=len(MYSQL_ROWS))))
        stack.enter_context(mock.patch.object(postgres, '_driver', lambda: pg))
        stack.enter_context(mock.patch.object(mysql, '_driver', lambda: my))
        return stack

    def fetch(self, *args, **kwargs):
        with self._patched():
            return self.backend.fetch(*args, **kwargs)

    def run_write(self, *args, **kwargs):
        with self._patched():
            return self.backend.run_write(*args, **kwargs)


def database_resolver():
    """`(connection_id) -> backend`, serving exactly connections '1' (Postgres), '2' (MySQL)
    and '3' (an engine no file serves — refused by sentence before any driver). A blank id
    never reaches it — the shared executor refuses first — and any other id is a
    LookupError, because a case that names one is a case with a typo, not a behaviour."""

    def resolve(cid):
        cfg = _CONNECTIONS.get(str(cid))
        if cfg is None:
            raise LookupError(f'the parity resolver serves connections 1-3 only, not {cid!r}')
        return _OverFakeDrivers(LiveDatabaseBackend(dict(cfg), {'password': 'x'}))

    return resolve


def scripted_model(replies):
    """The script both runners install: hands back `replies` in order, each as a `Reply`
    (a bare `str` becomes a reply that reports no usage).

    INSTALLED BELOW THE PLANE'S METRICS SEAM — where the vendor client (cloud) or the SDK
    runner (local) sits — never at `_run_agent` / `_llm_text`. Those two functions are
    where each plane reads a pass's usage; a fake there proves the parse-and-retry
    contract and silently fakes the metering away with it.

    Overrunning the script is an ERROR, not a silently repeated last reply — "the engine
    called the model three times for a two-attempt contract" is exactly the kind of drift
    this harness exists to see.
    """
    remaining = [r if isinstance(r, Reply) else Reply(r) for r in replies]

    def reply(*_args, **_kwargs):
        if not remaining:
            raise AssertionError(
                'the engine asked the model for more replies than the case scripted '
                f'({len(replies)})'
            )
        return remaining.pop(0)

    return reply


# ── case shape ────────────────────────────────────────────────────────────────


@dataclass(frozen=True)
class Usage:
    """What one scripted reply COST, in the words both planes share rather than either
    vendor's. `input_tokens` is the part of the prompt NOT served from cache and
    `cache_read` the part that was, so `headline` — what the vendor bills as input in
    total — is their sum. There is no cache-WRITE count: only one plane can report one
    (NODE_OBSERVABILITY_PLAN, PR-2 §5), so a case may not script it."""

    input_tokens: int
    output_tokens: int
    cache_read: int = 0

    @property
    def headline(self):
        return self.input_tokens + self.cache_read


@dataclass(frozen=True)
class Reply:
    """One scripted model reply: its text and, when the case cares what the pass cost,
    its usage. A bare `str` in `Case.replies` is a reply that reports NO usage — the
    subscription turn that says nothing — and a case that reads metrics off it must
    expect None, never zero."""

    text: str
    usage: Usage | None = None


@dataclass(frozen=True)
class Case:
    """One behaviour, asked of whichever engine the runner points it at.

    `check(outputs, status)` gets `{node_id: outputs}` for every node that produced any,
    plus the run's terminal status ('done' | 'handled' | 'failed' — the same vocabulary
    on both planes), and raises AssertionError NAMING THE BEHAVIOUR when the engine is
    wrong. The message is the thing a future reader sees when a plane goes red, so it
    says what the engine must do, never what the assertion compared.
    """

    name: str
    nodes: list[dict[str, Any]]
    edges: list[dict[str, Any]]
    check: Callable[[dict[str, Any], str], None]
    trigger_payload: dict[str, Any] = field(default_factory=dict)
    replies: tuple[str | Reply, ...] = ()
    skill_returns: tuple[str, ...] = ()
    # Optional second hook, for behaviour that is NOT in a node's outputs. It gets
    # `{node_id: {'status', 'error', 'trace', 'outputs'}}` for EVERY node the engine
    # recorded, skipped ones included. `check` alone cannot see a skipped node apart
    # from a node that ran and returned nothing, and cannot see a failed node's message
    # at all — which is exactly what "a path that ended because a condition sent it
    # elsewhere must SAY so" is about.
    check_nodes: Any = None


def node(nid, ntype, **cfg):
    """A BUILDER-shaped node (`config.cfg`) — the shape both planes' `_translate` takes."""
    return {'id': nid, 'type': ntype, 'config': {'cfg': cfg}}


def edge(source, target, branch=None):
    return {'source': source, 'target': target, 'branch': branch}


def _want(got, expected, why):
    if got != expected:
        raise AssertionError(f'{why}\n  expected: {expected!r}\n  got:      {got!r}')


def _want_status(status, expected, why):
    if status != expected:
        raise AssertionError(f'{why} (run status was {status!r}, expected {expected!r})')
