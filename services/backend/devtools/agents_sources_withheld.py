"""The sources an agent's turn may not use: told by kind alone, so the agent can say why it couldn't
check one and who to ask. Only id, integration and public_config are read, never a secret; the
rows stay out of every list, tool and dial (`agents_sources.source_rows` never holds them)."""

from __future__ import annotations

from credentials_core.sources import hosted_id, is_source
from integrations.mcp import preset_for

from .agents_sources import actor_of
from .connection_scope import withheld, workspace_of

WITHHELD = (
    'Some sources exist that whoever asked can’t use: {kinds}. Only if answering needs one, say '
    'you couldn’t check it because they don’t have access to it, and that they can ask {who}. '
    'Otherwise don’t mention them.'
)
DATABASE, SERVER, ANY_ADMIN = 'a database', 'an MCP server', 'a workspace admin'


def line(turn) -> str:
    """'' when every source it is ticked for is theirs to use."""
    agent = turn.agent
    ids = agent.sources['ids']
    found = withheld(actor_of(turn), agent.project, agent.workspace).filter(enabled=True)
    kinds = {
        _kind(r)
        for r in found.values('id', 'integration', 'public_config')
        if (ids is None or str(r['id']) in ids) and (r['integration'] == 'database' or is_source(r))
    }
    if not kinds:
        return ''
    said = ', '.join(sorted(kinds, key=str.casefold))
    return WITHHELD.format(kinds=said, who=who_to_ask(workspace_of(agent.project, agent.workspace)))


def _kind(row) -> str:
    if row['integration'] == 'database' or hosted_id(row):
        return DATABASE
    preset = preset_for((row['public_config'] or {}).get('preset') or '')
    return preset.name if preset else SERVER


def who_to_ask(workspace) -> str:
    """Up to two active owners, then admins, by name."""
    from .api.core_projects import ADMIN_ROLES
    from .models import WorkspaceMembership

    Role = WorkspaceMembership.Role
    found = WorkspaceMembership.objects.filter(
        workspace=workspace, status=WorkspaceMembership.Status.ACTIVE, role__in=ADMIN_ROLES
    ).select_related('user')
    # Only a set name: a username is often the email, which must not reach a channel.
    ranked = sorted(found, key=lambda m: (m.role != Role.OWNER, m.pk))
    names = [n for n in (m.user.get_full_name().strip() for m in ranked) if n][:2]
    if not names:
        return ANY_ADMIN
    return f'{" or ".join(names)} ({"admin" if len(names) == 1 else "admins"})'
