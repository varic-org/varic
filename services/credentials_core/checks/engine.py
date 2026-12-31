"""Run the table against one server, under one clock, and say what it adds up to.

ORDER, SKIPS AND CRASHES. Checks run in the spec's order. One whose `requires` did not pass
is Skipped with its named reason; once the clock is spent the rest are Skipped ("Time ran
out"); a Stop skips the rest ("Stopped"). A check that raises is Inconclusive with a fixed
sentence — one broken check never takes the run down.

THE PIN. On the cloud plane the address is judged once, here, and the whole run dials the
address it judged (`bounded.pinned`), every check and the legacy pieces alike.

THE ROLL-UP (spec §3, D1): a required check that FAILED, or that the clock never reached,
blocks saving; nothing else does. Required checks run FIRST (orders 1–12), so the clock
reaches every one of them before it is spent on anything that only warns. Inconclusive (a
timeout) never blocks — a cold laptop model timing out is not evidence of breakage.
"""

import contextlib
import logging
from datetime import datetime, timezone

from llm_core import budget as _budget

from .. import bounded, compat, serverprobe, urlguard
from . import catalog
from .c_connect import wire_name
from .c_window import needs_about
from .context import Stopped
from .result import (
    CHECK_BROKE,
    FAILED,
    INCONCLUSIVE,
    OPTIONAL,
    PASSED,
    RECOMMENDED,
    REQUIRED,
    SKIPPED,
    STOPPED,
    TIME_RAN_OUT,
    UNSUPPORTED,
    Result,
)

log = logging.getLogger('varic.checks')

READY = 'ready'
WARNINGS = 'ready_with_warnings'
NOT_READY = 'not_ready'
STOPPED_VERDICT = 'stopped'

_CONNECT = (serverprobe.REACHABLE, serverprobe.KEY, serverprobe.MODEL, serverprobe.WIRE)


def run(ctx, on_result=None):
    """Every check in order → the report. `on_result(row)` is called as each one settles."""
    ctx.refusal, addresses = urlguard.judge(ctx.base_url, private_ok=ctx.private_ok)
    pin = None if ctx.private_ok or ctx.refusal else urlguard.pin_for(ctx.base_url, addresses)
    stopped = False
    plane = contextlib.nullcontext() if ctx.private_ok else bounded.cloud()
    with (
        plane,
        bounded.counting(ctx.calls),
        bounded.pinned(*pin) if pin else contextlib.nullcontext(),
    ):
        for c in catalog.ordered():
            stopped = stopped or ctx.cancelled()
            if stopped:
                result = Result(c.id, SKIPPED, STOPPED)
            elif ctx.spent():
                result = Result(c.id, SKIPPED, TIME_RAN_OUT)
            elif any(_status(ctx, d) != PASSED for d in c.requires):
                result = Result(c.id, SKIPPED, c.skip_reason)
            else:
                try:
                    result = c.run(ctx)
                except Stopped:
                    stopped = True
                    result = Result(c.id, SKIPPED, STOPPED)
                except Exception:
                    log.exception('check %s raised', c.id)
                    # A crash is not a timeout (G1): FAILED, so a required one blocks.
                    result = Result(c.id, FAILED, CHECK_BROKE)
            ctx.results[c.id] = result
            if on_result is not None:
                on_result(row(c, result, ctx))
        legacy = projection(ctx, stopped)
    rows = [row(c, ctx.results[c.id], ctx) for c in catalog.ordered()]
    note = '' if ctx.refusal else urlguard.http_note(ctx.base_url, addresses)
    return {
        'v': 1,
        'model': ctx.model,
        'requested_model': ctx.requested_model,
        'models': list(ctx.models),
        'embedding_models': list(ctx.embedders),
        'needs_model': ctx.needs_model,
        'wire': ctx.wire,
        'min_window': needs_about(ctx.kit.min_window),
        'requests': len(ctx.calls),
        'rows': rows,
        **rollup(rows, stopped),
        'legacy': legacy,
        **({'http_note': note} if note else {}),
    }


def _status(ctx, check_id):
    found = ctx.results.get(check_id)
    return found.status if found else None


def row(c, result, ctx):
    out = result.row()
    out.update(title=c.title, tier=c.tier, features=c.features, explain=_explain(c, ctx))
    return out


def _explain(c, ctx):
    speed = (ctx.results.get('speed') or Result('', '')).facts
    facts = {
        'window': f'{ctx.window:,}' if ctx.window else 'an unknown number of',
        'min_window': f'{needs_about(ctx.kit.min_window):,}',
        'wire': wire_name(ctx.wire),
        'first': speed.get('first', '?'),
        'rate': speed.get('rate', '?'),
    }
    return c.explain.format_map(facts)


#: Required checks that must positively PASS (E3): an Inconclusive one blocks too.
MUST_PASS = ('tool_call', 'agent_path')


def rollup(rows, stopped=False):
    """`{verdict, blocking, unfinished, unconfirmed, warnings}` — the one place the save rule
    lives; the Save route and the panel both read it and neither re-derives it.

    A REQUIRED check blocks when it Failed, was Skipped for any reason but Stop (its
    prerequisite did not pass, or the clock ran out — G1, D1), or is one of `MUST_PASS` and
    could not be confirmed (E3). `unfinished` (clock) and `unconfirmed` (E3) are the parts
    of `blocking` whose remedy is "test again", not "fix"."""
    required = [r for r in rows if r['tier'] == REQUIRED]
    unfinished = [
        r['id'] for r in required if r['status'] == SKIPPED and r['reason'] == TIME_RAN_OUT
    ]
    unconfirmed = [
        r['id'] for r in required if r['id'] in MUST_PASS and r['status'] == INCONCLUSIVE
    ]
    # A required check that is Unsupported (only "Runs agents" can be) blocks like a failure.
    failed = [r['id'] for r in required if r['status'] in (FAILED, UNSUPPORTED)]
    # Skipped because a prerequisite did not pass: named only when no failure already
    # explains it (a refused key leaves eleven skips behind it; the key is what to fix).
    orphaned = [
        r['id']
        for r in required
        if r['status'] == SKIPPED and r['reason'] not in (STOPPED, TIME_RAN_OUT) and not failed
    ]
    blocking = [
        r['id']
        for r in required
        if r['id'] in failed
        or r['id'] in orphaned
        or r['id'] in unfinished
        or r['id'] in unconfirmed
    ]
    warnings = []
    for r in rows:
        kind = _warning(r)
        if kind:
            warnings.append({'id': r['id'], 'kind': kind})
    if stopped:
        verdict = STOPPED_VERDICT
    elif blocking:
        verdict = NOT_READY
    else:
        verdict = WARNINGS if warnings else READY
    return {
        'verdict': verdict,
        'blocking': blocking,
        'unfinished': unfinished,
        'unconfirmed': unconfirmed,
        'warnings': warnings,
    }


def _warning(r):
    tier, status = r['tier'], r['status']
    if tier == OPTIONAL:
        return ''
    if status == SKIPPED and r['reason'] == TIME_RAN_OUT:
        return '' if tier == REQUIRED else 'time_ran_out'
    if tier == REQUIRED and status == INCONCLUSIVE:
        return '' if r['id'] in MUST_PASS else 'unconfirmed'
    if status == PASSED and r['total'] and r['passed'] < r['total']:
        return 'partial'
    if tier == RECOMMENDED and status in (FAILED, INCONCLUSIVE):
        return 'recommended'
    return ''


def projection(ctx, stopped):
    """The run as today's `Verdict` fields, so every existing reader of a stored connection
    reads exactly what it read before. `tool_support` and the compat entry are the TESTED
    model's; the other listed chat models get today's light `compat.measure` in the leftover
    clock, so no reader of the record loses what the old probe measured."""
    failed = next((ctx.results[i] for i in _CONNECT if _status(ctx, i) == FAILED), None)
    if failed is not None or not ctx.wire:
        return {
            'ok': False,
            'error': failed.reason if failed else '',
            'needs_model': ctx.needs_model,
            'models': [],
            'embedding_models': [],
            'tool_support': '',
            'compat': {},
        }
    facts = {}
    for i in ('window', 'thinking_fit'):
        facts.update((ctx.results.get(i) or Result('', '')).facts)
    tools = (ctx.results.get('tool_call') or Result('', '')).facts.get('tool_support')
    tools = tools or serverprobe.TOOL_SUPPORT_UNKNOWN
    needs, count = facts.get('needs'), facts.get('needs_tokens')
    entries = {
        ctx.model: {
            'tools': tools,
            'window': ctx.window,
            'window_source': facts.get('window_source'),
            'accepts': facts.get('accepts') or [],
            'needs': needs,
            'needs_tokens': count,
            'verdict': _budget.fit(ctx.window, needs, count),
            'thinks': bool(facts.get('thinks')),
        }
    }
    others = [m for m in ctx.models if m not in entries and m not in ctx.embedders]
    if others and not stopped and not ctx.spent():
        # No regression for the rest of the list (F4): today's light measurement — tools,
        # window, thinking switch, needs — in whatever clock the checks left.
        try:
            measured = ctx.watched(
                lambda: compat.measure(
                    ctx.base_url,
                    ctx.headers,
                    others,
                    ctx.until,
                    listing=ctx.listing,
                    wire=ctx.wire,
                    read_headers=ctx.read_headers,
                )
            )
            entries.update(measured['models'])
        except Stopped:
            pass
    now = datetime.now(timezone.utc)  # noqa: UP017
    return {
        'ok': True,
        'error': '',
        'needs_model': False,
        'models': list(ctx.models),
        'embedding_models': list(ctx.embedders),
        'tool_support': tools,
        'compat': {
            'measured_at': now.isoformat(timespec='seconds'),
            'models': entries,
            'wire': ctx.wire,
        },
    }


def summary(report, run_at):
    """What a saved connection keeps of a run: statuses, never evidence (spec §6)."""
    return {
        'v': 1,
        'run_at': run_at,
        'tested_model': report['model'],
        'verdict': report['verdict'],
        'min_window': report['min_window'],
        'blocking': list(report['blocking']),
        'statuses': {
            r['id']: {'status': r['status'], 'passed': r['passed'], 'total': r['total']}
            for r in report['rows']
        },
    }
