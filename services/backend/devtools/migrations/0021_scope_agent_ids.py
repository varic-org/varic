from django.db import migrations


def scope_agent_ids(apps, schema_editor):
    DevToolsAgent = apps.get_model('devtools', 'DevToolsAgent')
    DevToolsTicket = apps.get_model('devtools', 'DevToolsTicket')

    # Snapshot upfront so newly-created rows don't re-enter the loop
    agents = list(DevToolsAgent.objects.all())
    for agent in agents:
        if agent.project_id is None:
            continue
        if '-domain-' in agent.id:
            # Already scoped (e.g. from a prior partial run); skip
            continue
        new_id = f"{agent.project_id}-{agent.id}"
        DevToolsTicket.objects.filter(agent=agent.id, project_id=agent.project_id).update(agent=new_id)
        DevToolsAgent.objects.create(
            id=new_id,
            description=agent.description,
            body=agent.body,
            owner_id=agent.owner_id,
            project_id=agent.project_id,
            created_at=agent.created_at,
            updated_at=agent.updated_at
        )
        agent.delete()


class Migration(migrations.Migration):

    dependencies = [
        ('devtools', '0020_alter_devtoolsagent_project_and_more'),
    ]

    atomic = False

    operations = [
        migrations.RunPython(scope_agent_ids, migrations.RunPython.noop),
    ]
