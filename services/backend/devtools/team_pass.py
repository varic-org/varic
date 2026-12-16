"""A member's team pass (CONTRACT.md "Team pass"): what the desktop app holds so local work can
spend this workspace's TEAM keys through the `/llm/` proxy without ever seeing one.

It carries the providers the workspace holds a team key or model server for, and nothing about
the work that will spend it: no project, no folder. Hosted never learns of local projects.
"""

from __future__ import annotations

from datetime import timedelta

from django.utils import timezone

from . import llm_tokens, team_databases, team_github, team_projects, team_web
from .credresolve import ANY_MODEL, WORKSPACE, resolved_keys, server_for
from .models import JobLlmToken

#: Live passes per member per workspace; a mint past it revokes the oldest, so work already
#: running on one survives a single refresh.
LIVE_PASSES = 2
MINTS_PER_HOUR = 30


class Throttled(Exception):
    pass


def vendors(workspace) -> list[str]:
    held = {p for p, (_, whose) in resolved_keys(None, workspace=workspace).items()
            if whose == WORKSPACE}  # fmt: skip
    if server_for(None, workspace=workspace, model=ANY_MODEL):
        held.add('endpoint')
    return [v for v in llm_tokens.PROXIED if v in held]


#: What the pass says of the team's model server: its models and their Test server results, never
#: its address or key (the proxy holds those). The desktop lists and gates its models from it.
LISTING = ('models', 'embedding_models', 'tool_support', 'compat', 'checks')


def fingerprint(stored: dict) -> str:
    """THE one answer to "has the team's listing changed": the same on the pass and on a read
    of the server (`EndpointStatusOut.listing`), so the desktop compares two strings, never
    two encodings of the same JSON. '' for no server."""
    import hashlib
    import json

    if not stored.get('base_url'):
        return ''
    body = json.dumps({k: stored.get(k) for k in LISTING}, sort_keys=True, default=str)
    return hashlib.sha256(body.encode()).hexdigest()[:16]


def listing(workspace) -> dict:
    stored = server_for(None, workspace=workspace, model=ANY_MODEL)
    found = {k: stored[k] for k in LISTING if k in stored}
    return {**found, 'fingerprint': fingerprint(stored)} if found else found


def harness_row(h) -> dict:
    """A harness as the resolver takes it: its id, name, models and switches."""
    return {
        'id': h.id, 'name': h.name, 'worker_model': h.worker_model, 'review_model': h.review_model,
        'worker_effort': h.worker_effort or None, 'review_effort': h.review_effort or None,
        'premap_enabled': h.premap_enabled, 'arch_review_enabled': h.arch_review_enabled,
        'agent_models': dict(h.agent_models or {}),
    }  # fmt: skip


def harness_rev(h) -> str:
    """What a harness runs, as one string: the same on the pass and on `WorkspaceOut`, so the
    desktop sees an EDIT of the team's default (its id unchanged) and mints again."""
    import hashlib
    import json

    return hashlib.sha256(json.dumps(harness_row(h), sort_keys=True).encode()).hexdigest()[:16]


def mint(user, workspace) -> dict:
    recent = JobLlmToken.objects.filter(
        kind=JobLlmToken.Kind.MEMBER, user=user, created_at__gte=timezone.now() - timedelta(hours=1)
    )
    if recent.count() >= MINTS_PER_HOUR:
        raise Throttled('Too many team passes this hour. Try again later.')
    live = list(llm_tokens.live_members(user, workspace).order_by('-created_at', '-id'))
    stale = [t.pk for t in live[LIVE_PASSES - 1 :]]
    JobLlmToken.objects.filter(pk__in=stale).update(revoked_at=timezone.now())
    carried = vendors(workspace)
    plain = llm_tokens.mint_member(user, workspace, carried)
    row = JobLlmToken.objects.get(token_hash=llm_tokens.hash_token(plain))
    return {
        'token': plain,
        'prefix': row.prefix,
        'vendors': carried,
        'base_urls': llm_tokens.base_urls(carried),
        'expires_at': row.expires_at,
        'spend_cap_usd': str(row.spend_cap_usd.normalize()),
        'workspace': {'id': workspace.id, 'name': workspace.name},
        'server': listing(workspace) if 'endpoint' in carried else {},
        # The team's default harness, so work on the desktop with none of its own (and none of
        # the person's own) runs on it (`harness.resolve.workspace_default`). Model ids, no secret.
        'harness': harness_row(workspace.harness) if workspace.harness_id else {},
        'harness_rev': harness_rev(workspace.harness) if workspace.harness_id else '',
        # The team's GitHub, so chat on the desktop can read its repositories through this
        # server (`team_github`): a name, an id and whether it is usable, never the token.
        'github': team_github.listing(workspace),
        # The team's databases, so chat and agents on the desktop query them through this
        # server (`team_databases`): names, ids and engines, never a password or a host.
        'databases': team_databases.listing(workspace),
        # Where chat on the desktop lists and reads the team's projects' code (`team_projects`):
        # two addresses, never a project, a box or a token.
        'projects': team_projects.listing(),
        # Where chat and agents on the desktop search the web (`team_web`): this server's
        # search route, {} when it runs no search service.
        'web': team_web.listing(),
    }


def revoke(user, workspace) -> int:
    return llm_tokens.revoke_member(user, workspace)
