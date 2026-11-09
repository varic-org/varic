"""A finished Test server run, for tests that exercise what a save does with one
(`endpoint_checks.adopt`). Beside the source and named `*_harness.py` per the rulebook:
Django discovery never collects it.

BY DEFAULT THE REPORT IS THE ENGINE'S (F12): `checks.run` against a `FakeServer`, so a
save test reads the roll-up the product computes, not one written by hand. `clock_out_at`
spends the clock right after that check, for the "ran out of time" cases.

`verdict=` (a `tested(...)` dict) is for the STORAGE tests that pin what lands in the blob
for shapes the engine would refuse to save (a `no-tools` server, say): it becomes the legacy
projection of an otherwise passing run.
"""

from contextlib import ExitStack
from datetime import timedelta
from unittest import mock

from django.utils import timezone

from credentials_core import ENDPOINT_SERVER_LOCAL, checks
from credentials_core.checks.fake_servers_harness import FakeServer, serving

from . import endpoint_checks
from .models import EndpointCheckRun


def public_dns(host, *args, **kwargs):
    """`socket.getaddrinfo` for tests on the cloud kind: an IP literal resolves to itself (so
    a private one is still refused), any name to one public address. Nothing is looked up."""
    import ipaddress
    import socket

    try:
        ip = str(ipaddress.ip_address(host))
    except ValueError:
        ip = '93.184.216.34'
    return [(socket.AF_INET, socket.SOCK_STREAM, 6, '', (ip, 443))]


class _Clock(checks.Ctx):
    """A run whose clock is spent the moment `out_at` has a result."""

    out_at = ''

    def spent(self):
        return bool(self.out_at and self.out_at in self.results) or super().spent()


def engine_report(base_url, token='', model='', *, fake=None, private_ok=True, clock_out_at=''):
    ctx = _Clock(base_url, token, private_ok=private_ok, kit=checks.plain(), model=model)
    ctx.out_at = clock_out_at
    with ExitStack() as stack:
        stack.enter_context(mock.patch('socket.getaddrinfo', side_effect=public_dns))
        stack.enter_context(serving(fake or FakeServer(models=(model or 'qwen3:8b',))))
        return checks.run(ctx)


def tested(ok=True, error='', *, models=(), embedding_models=(), tool_support='', compat=None,
           needs_model=False):  # fmt: skip
    """The legacy projection (`checks.engine.projection`) a save reads, written by hand."""
    return {
        'ok': ok,
        'error': error,
        'needs_model': needs_model,
        'models': list(models),
        'embedding_models': list(embedding_models),
        'tool_support': tool_support,
        'compat': dict(compat or {}),
    }


def _legacy_report(legacy, model):
    report = engine_report('http://localhost:11434', model=model or 'qwen3:8b')
    report['legacy'] = legacy
    if not legacy['ok']:
        report.update(verdict='not_ready', blocking=['key_accepted'])
    report['model'] = model or (legacy['models'][0] if legacy['models'] else 'qwen3:8b')
    return report


def finished_run(
    user,
    project,
    *,
    base_url,
    token='',
    model='',
    fake=None,
    clock_out_at='',
    verdict=None,
    state=EndpointCheckRun.State.DONE,
    age=timedelta(0),
    kind=None,
):
    kind = kind or endpoint_checks.kind_for(project)
    if verdict is not None:
        report = _legacy_report(verdict, model)
    else:
        report = engine_report(
            base_url,
            token,
            model,
            fake=fake,
            private_ok=kind == ENDPOINT_SERVER_LOCAL,
            clock_out_at=clock_out_at,
        )
    now = timezone.now()
    run = EndpointCheckRun.objects.create(
        started_by=user,
        project=project,
        kind=kind,
        fingerprint=endpoint_checks.fingerprint(kind, base_url, token, model),
        model=model,
        tested_model=report['model'],
        state=state,
        seq=len(report['rows']),
        results={r['id']: r for r in report['rows']},
        report=report,
        finished_at=now - age,
    )
    if age:
        EndpointCheckRun.objects.filter(pk=run.pk).update(created_at=now - age)
    return run


def passed(*models):
    """A connection's Test server record with each of `models` Ready — for tests that need a
    connected server whose models may run (D2, E1), and are not about the test itself."""
    return {
        'v': 2,
        'models': {
            m: {'v': 1, 'tested_model': m, 'verdict': 'ready', 'blocking': [], 'statuses': {}}
            for m in models
        },
    }
