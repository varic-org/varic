"""Job LLM tokens: what a box job holds instead of a model key (R435).

Minted per held unit when the box asks for its credential (H6, or `/runner/credentials/` for
the runner a box supervises) -- not on the claim, which holds the advisory lock and carries no
secret. Revoked when the unit ends (`host_work._end`, both the result and the lost path).
boxlink resolves them (`resolve`) and records each call's spend (`record`).

A member pass (`vmp_…`, `mint_member`) is the same token for one person's local work on the
desktop: it names a member and a workspace, never a project, and spends that workspace's team
keys (CONTRACT.md "Team pass").
"""

from __future__ import annotations

import secrets
from datetime import timedelta
from decimal import Decimal

from django.conf import settings
from django.db.models import Sum
from django.utils import timezone

from . import providers
from .boxes import hash_token
from .models import AgentTurn, HostWork, JobLlmToken, LlmProxyUsage

PREFIX = 'vjt_'
MEMBER_PREFIX = 'vmp_'
#: A backstop only: revocation at the unit's end is what normally kills a token.
TTL = timedelta(hours=24)
MEMBER_TTL = timedelta(hours=12)
#: A job's whole life; a member's day in one workspace, across passes (`spent`).
SPEND_CAP_USD = Decimal('25')
#: Every vendor `/llm/` carries (`boxlink.llm_routes`): what a job token or a team pass opens.
PROXIED = tuple(p['id'] for p in providers.REGISTRY if p['proxied'])
_PATHS = {p['id']: p['proxy'] for p in providers.REGISTRY}


def mint(work: HostWork, vendors) -> str:
    plain = PREFIX + secrets.token_urlsafe(32)
    JobLlmToken.objects.create(
        token_hash=hash_token(plain),
        prefix=plain[:12],
        project_id=work.project_id,
        workspace_id=work.workspace_id,
        host_work=work,
        vendors=list(vendors),
        expires_at=timezone.now() + TTL,
        spend_cap_usd=SPEND_CAP_USD,
    )
    return plain


def mint_member(user, workspace, vendors) -> str:
    plain = MEMBER_PREFIX + secrets.token_urlsafe(32)
    JobLlmToken.objects.create(
        token_hash=hash_token(plain),
        prefix=plain[:12],
        kind=JobLlmToken.Kind.MEMBER,
        user=user,
        workspace=workspace,
        vendors=list(vendors),
        expires_at=timezone.now() + MEMBER_TTL,
        spend_cap_usd=SPEND_CAP_USD,
    )
    return plain


def live_members(user, workspace):
    return JobLlmToken.objects.filter(
        kind=JobLlmToken.Kind.MEMBER,
        user=user,
        workspace=workspace,
        revoked_at__isnull=True,
        expires_at__gt=timezone.now(),
    )


def revoke_member(user, workspace) -> int:
    return live_members(user, workspace).update(revoked_at=timezone.now())


def bucket_key(token: JobLlmToken) -> str:
    """The proxy's rate bucket: a job's project (its workspace when it has none), or a member in
    one workspace."""
    if token.kind == JobLlmToken.Kind.MEMBER:
        return f'm{token.user_id}:w{token.workspace_id}'
    return f'p{token.project_id}' if token.project_id is not None else f'w{token.workspace_id}'


def revoke(work: HostWork) -> int:
    return JobLlmToken.objects.filter(host_work=work, revoked_at__isnull=True).update(
        revoked_at=timezone.now()
    )


def resolve(plain: str):
    """The live token row for `plain`, or None (unknown, revoked or expired)."""
    if not plain.startswith((PREFIX, MEMBER_PREFIX)) or not plain.isascii():
        return None
    return (
        JobLlmToken.objects.filter(
            token_hash=hash_token(plain), revoked_at__isnull=True, expires_at__gt=timezone.now()
        )
        .select_related('project')
        .first()
    )


def counted(token: JobLlmToken):
    """The calls that count against `token`'s cap: its own for a job; for a member's pass, all
    that member made in that workspace over the last day, on every pass, so a fresh pass is
    not a fresh budget."""
    if token.kind != JobLlmToken.Kind.MEMBER:
        return token.usage
    # The usage row's own columns (`record` fills them), so the (user, workspace, created_at)
    # index bounds the scan to one day, not the member's whole history.
    return LlmProxyUsage.objects.filter(
        user_id=token.user_id,
        workspace_id=token.workspace_id,
        created_at__gte=timezone.now() - timedelta(days=1),
        token__kind=JobLlmToken.Kind.MEMBER,
    )


def spent(token: JobLlmToken) -> Decimal:
    return counted(token).aggregate(total=Sum('cost_usd'))['total'] or Decimal('0')


def record(token: JobLlmToken, **fields) -> LlmProxyUsage:
    """One proxied call, with who spent it: the member a pass belongs to, or the agent turn's
    sender and agent for a job."""
    if token.kind == JobLlmToken.Kind.MEMBER:
        who = {'sent_by_id': token.user_id}
    else:
        who = (
            AgentTurn.objects.filter(work_id=token.host_work_id)
            .values('agent_id', 'sent_by_id')
            .first()
            or {}
        )
    return LlmProxyUsage.objects.create(
        token=token,
        project_id=token.project_id,
        workspace_id=token.workspace_id,
        host_work_id=token.host_work_id,
        agent_id=who.get('agent_id'),
        user_id=who.get('sent_by_id'),
        **fields,
    )


def base_urls(vendors=PROXIED) -> dict:
    """Where a CLI points for each vendor: the same public host the box already talks to. A
    project's (or team's) own server is relayed too, so a box never learns its address or key."""
    root = settings.PUBLIC_APP_URL
    return {v: f'{root}/llm/{_PATHS[v]}' for v in vendors}


def box_unit_for(project):
    """The runner unit a box is running for this project right now, or None (the fleet)."""
    from .host_demand import LANES

    return (
        HostWork.objects.filter(project=project, kind__in=list(LANES), state=HostWork.State.RUNNING)
        .exclude(host=None)
        .order_by('-claimed_at')
        .first()
    )
