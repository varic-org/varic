from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('devtools', '0155_agent_memory_kept_by_varic'),
    ]

    operations = [
        migrations.RemoveConstraint(
            model_name='hostwork',
            name='one_active_unit_per_project_kind',
        ),
        migrations.AlterField(
            model_name='hostwork',
            name='kind',
            field=models.CharField(choices=[('setup', 'Work out how to run this project'), ('tickets', 'Work the queued tickets'), ('rulebook_scan', "Learn this repo's conventions"), ('clone', 'Copy the code onto a box'), ('purge', 'Remove the code from a box'), ('agents', 'Run an agent turn'), ('check', "Run a job's check script")], default='setup', max_length=20),
        ),
        migrations.AddConstraint(
            model_name='hostwork',
            constraint=models.UniqueConstraint(condition=models.Q(('state__in', ['queued', 'running']), models.Q(('kind__in', ['clone', 'purge', 'agents', 'check']), _negated=True)), fields=('project', 'kind'), name='one_active_unit_per_project_kind'),
        ),
    ]
