"""A usage row's channel person now lives on its `person`; the copied name, email and id go."""

from django.db import migrations


class Migration(migrations.Migration):
    dependencies = [
        ('devtools', '0227_outside_person'),
    ]

    operations = [
        migrations.RemoveField(model_name='agentusage', name='invoker_email'),
        migrations.RemoveField(model_name='agentusage', name='invoker_name'),
        migrations.RemoveField(model_name='agentusage', name='invoker_ref'),
    ]
