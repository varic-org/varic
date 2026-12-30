"""The sources an agent's turn may not use: told by kind alone, so the agent can say why it couldn't
check one and who to ask. Only id, integration and public_config are read, never a secret; the
rows stay out of every list, tool and dial (`agents_sources.source_rows` never holds them)."""

from __future__ import annotations

from credentials_core.sources import hosted_id, is_source
from integrations.mcp import preset_for

from .agents_sources import run_as
from .connection_scope import SYSTEM, withheld, workspace_of

WITHHELD = (
    'Some sources exist that whoever asked can’t use: {kinds}. Only if answering needs one, say '
    'you couldn’t check it because they don’t have access to it, and that they can ask {who}. '
    'Otherwise don’t mention them.'
)
BUILDER = (
    'Some sources exist that this run can’t use, because nobody asked for it and it uses the access '
    'of {builder}, who built you: {kinds}. Only if the work needs one, say you couldn’t check it '
    'because {builder} doesn’t have access to it, and that {who} can give it. Otherwise don’t '
    'mention them.'
)
NOBODY = (
    'Some sources exist that this run can’t use, because nobody asked for it and only chosen '
    'people may use them: {kinds}. Only if the work needs one, say you couldn’t check it, and that '
    '{who} can help. Otherwise don’t mention them.'
)
A_BUILDER = 'the person who built you'
DATABASE, SERVER, ANY_ADMIN = 'a database', 'an MCP server', 'a workspace admin'


def line(turn) -> str:
    """'' when every source it is ticked for is its run's to use (`agents_sources.run_as`)."""
    agent = turn.agent
    ids = agent.sources['ids']
    actor, asked = run_as(turn)
    found = withheld(actor, agent.project, agent.workspace).filter(enabled=True)
    kinds = {
        _kind(r)
        for r in found.values('id', 'integration', 'public_config')
        if (ids is None or str(r['id']) in ids) and (r['integration'] == 'database' or is_source(r))
    }
    if not kinds:
        return ''
    said = ', '.join(sorted(kinds, key=str.casefold))
    who = who_to_ask(workspace_of(agent.project, agent.workspace))
    if asked:
        return WITHHELD.format(kinds=said, who=who)
    if actor is SYSTEM:
        return NOBODY.format(kinds=said, who=who)
    # Only a set name: a username is often the email, which must not reach a channel.
    builder = actor.get_full_name().strip() or A_BUILDER
    return BUILDER.format(kinds=said, who=who, builder=builder)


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
