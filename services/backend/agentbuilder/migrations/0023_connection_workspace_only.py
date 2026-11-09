"""Every integration `Connection` is its workspace's, and a workspace holds ONE GitHub
connection and ONE Slack team (R617). Integrations connect once per workspace, and the only
Integrations page left is the workspace's: a row a project connected earlier (`project` set)
could neither be seen nor removed there, yet still acted ahead of the workspace's row for that
project. No grandfathering -- each such row moves to its project's workspace.

A soft-deleted project's rows do not move: they are purged, as the project's purge would
have. Moving them would make a deleted project's secret live again and out of purge's reach.

A moved GitHub row keeps no `public_config.repo`: that was one project's repo, and on the
shared row every project would read it as its own. `Project.github_repo` is the repo.

Where a workspace then holds several GitHub rows, or several Slack rows, the most recently
updated usable row stays and the rest go; two different Slack teams keep the most recent and
say so in the log. A workflow node that named a removed row by id (`connection`) is pointed at
the kept one -- in its workflow, and in the spec of every run that can still resume (parked at a
gate, or running and waiting on a job), which replays its own copy of the nodes. Named resources (MCP sources, databases) are distinct by design and all stay.
A row whose project has no workspace has nowhere to land.

AI accounts are not integrations: a project may hold one of its own (`credresolve` writes and
reads that rung, and the project wizard offers it), so a provider's rows stay where they are.

Not reversible: afterwards a moved row cannot be told from one the workspace made.
"""

import logging

from django.db import migrations
from django.db.models import OuterRef, Subquery

#: `devtools.providers.ids()` on the day: the rows that stay on their project.
AI_PROVIDERS = {'anthropic', 'openai', 'google', 'openrouter', 'endpoint'}
#: A run in these may still execute nodes from its `spec` (`workflow/resume.py`).
RESUMABLE = ('running', 'awaiting_approval')
#: The integrations a workspace holds once.
ONE_PER_WORKSPACE = ('github', 'slack')

log = logging.getLogger('varic.agentbuilder')


def _repoint(value, moved):
    """`value` with every `connection` id in `moved` replaced by its kept row's id, in the
    type it was stored as."""
    if isinstance(value, list):
        return [_repoint(v, moved) for v in value]
    if not isinstance(value, dict):
        return value
    out = {k: _repoint(v, moved) for k, v in value.items()}
    cid = out.get('connection')
    if cid not in (None, '') and str(cid) in moved:
        kept = moved[str(cid)]
        out['connection'] = kept if isinstance(cid, int) else str(kept)
    return out


def to_the_workspace(apps, schema_editor):
    from credentials_core import row_state, usable

    Connection = apps.get_model('agentbuilder', 'Connection')
    WorkflowDefinition = apps.get_model('agentbuilder', 'WorkflowDefinition')
    WorkflowRun = apps.get_model('agentbuilder', 'WorkflowRun')
    Project = apps.get_model('devtools', 'Project')
    of_project = Project.objects.filter(pk=OuterRef('project_id')).values('workspace_id')[:1]
    integrations = Connection.objects.exclude(integration__in=AI_PROVIDERS)
    integrations.filter(project__deleted_at__isnull=False).delete()
    integrations.filter(project__isnull=False).update(
        workspace_id=Subquery(of_project), project=None
    )
    stranded, _ = integrations.filter(project__isnull=True, workspace__isnull=True).delete()
    if stranded:
        log.warning('0023: removed %s integration rows of projects in no workspace', stranded)

    held = {}
    for row in integrations.filter(project__isnull=True, integration__in=ONE_PER_WORKSPACE):
        held.setdefault((row.workspace_id, row.integration), []).append(row)
    moved = {}
    for (workspace_id, integration), rows in held.items():
        # The plane only decides whether a check is offered; a grant Slack or GitHub ended is
        # unusable on both, which is the one distinction that matters here.
        rows.sort(
            key=lambda r: (
                usable(row_state(r.public_config or {}, r.integration, 'cloud')),
                r.enabled,
                r.updated_at,
                r.pk,
            ),
            reverse=True,
        )
        kept, losers = rows[0], rows[1:]
        teams = {(r.public_config or {}).get('team_id') for r in rows} - {None, ''}
        if integration == 'slack' and len(teams) > 1:
            log.warning(
                '0023: workspace %s held Slack teams %s; kept %s',
                workspace_id,
                sorted(teams),
                (kept.public_config or {}).get('team_id'),
            )
        for loser in losers:
            moved[str(loser.pk)] = kept.pk
            loser.delete()
    for row in integrations.filter(integration='github'):
        if 'repo' in (row.public_config or {}):
            row.public_config = {k: v for k, v in row.public_config.items() if k != 'repo'}
            row.save(update_fields=['public_config'])

    if not moved:
        return
    for wf in WorkflowDefinition.objects.all():
        nodes = _repoint(wf.nodes, moved)
        if nodes != wf.nodes:
            wf.nodes = nodes
            wf.save(update_fields=['nodes'])
    for run in WorkflowRun.objects.filter(status__in=RESUMABLE):
        spec = _repoint(run.spec, moved)
        if spec != run.spec:
            run.spec = spec
            run.save(update_fields=['spec'])


class Migration(migrations.Migration):
    dependencies = [
        ('agentbuilder', '0022_skill_workspace'),
        ('devtools', '0165_workspace_keys'),
    ]

    operations = [migrations.RunPython(to_the_workspace, migrations.RunPython.noop)]
