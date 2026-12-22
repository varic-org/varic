"""Workflows hold no Slack step and start from no Slack mention.

A workflow whose trigger is a Slack mention (the seeded one included) is deleted; its past
runs stay. In every other workflow a Slack action step is taken out and the steps around it are
joined: each edge into the step is redrawn to what the step led to, keeping its own branch.
The "Debug a report" default's coding step then ends the graph, so it loses the soft-fail
switch that only fed a step after it.

No reverse: the removed steps cannot run.
"""

from django.db import migrations


def _cfg(node):
    return (node.get('config') or {}).get('cfg') or {}


def _is_slack_step(node):
    return node.get('type') == 'action' and _cfg(node).get('integration') == 'slack'


def _starts_from_slack(nodes):
    return any(
        n.get('type') == 'trigger' and _cfg(n).get('trigger') == 'slack.mention' for n in nodes
    )


def _targets(node_id, edges, gone, seen=()):
    """Where `node_id` leads once the removed steps are skipped, in edge order."""
    out = []
    for e in edges:
        if e.get('source') != node_id:
            continue
        t = e.get('target')
        if t in gone:
            found = [] if t in seen else _targets(t, edges, gone, (*seen, t))
        else:
            found = [t]
        out += [x for x in found if x not in out]
    return out


def without_slack_steps(nodes, edges):
    """(nodes, edges) with every Slack action step bypassed. Pure."""
    gone = {n.get('id') for n in nodes if _is_slack_step(n)}
    if not gone:
        return nodes, edges
    out = []
    for e in edges:
        if e.get('source') in gone:
            continue
        if e.get('target') not in gone:
            ends = [e.get('target')]
        else:
            ends = _targets(e['target'], edges, gone, (e['target'],))
        for t in ends:
            new = {**e, 'target': t}
            if new not in out:
                out.append(new)
    return [n for n in nodes if n.get('id') not in gone], out


def forwards(apps, schema_editor):
    WorkflowDefinition = apps.get_model('agentbuilder', 'WorkflowDefinition')
    WorkflowDefinition.objects.filter(seed_key='slack_mention').delete()
    for d in WorkflowDefinition.objects.all():
        nodes, edges = d.nodes or [], d.edges or []
        if _starts_from_slack(nodes):
            d.delete()
            continue
        new_nodes, new_edges = without_slack_steps(nodes, edges)
        if new_nodes is nodes:
            continue
        if d.kind == 'default' and d.seed_key == 'debug_report':
            leads = {e.get('source') for e in new_edges}
            for n in new_nodes:
                if n.get('id') == 'debugfix' and 'debugfix' not in leads:
                    _cfg(n).pop('on_failure', None)
        d.nodes, d.edges = new_nodes, new_edges
        d.save(update_fields=['nodes', 'edges'])


class Migration(migrations.Migration):
    dependencies = [('agentbuilder', '0030_drop_workspace_tags')]

    operations = [migrations.RunPython(forwards, migrations.RunPython.noop)]
