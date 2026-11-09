# Streams epic — Sprint 1 schema. See docs/private/STREAMS_PLAN.md.
# Promotes RunSession into a durable Stream (name + auto_close) and points tickets at
# their Stream (DevToolsTicket.stream, the claim-time source of truth). Additive + nullable
# — existing rows get name='', auto_close=True, stream=NULL and behave exactly as before.

from django.db import migrations, models
import django.db.models.deletion


class Migration(migrations.Migration):

    dependencies = [
        ('devtools', '0046_project_execution_mode_run_execution_mode'),
    ]

    operations = [
        migrations.AddField(
            model_name='runsession',
            name='name',
            field=models.CharField(blank=True, default='', max_length=200),
        ),
        migrations.AddField(
            model_name='runsession',
            name='auto_close',
            field=models.BooleanField(default=True),
        ),
        migrations.AddField(
            model_name='devtoolsticket',
            name='stream',
            field=models.ForeignKey(
                blank=True,
                null=True,
                on_delete=django.db.models.deletion.SET_NULL,
                related_name='tickets',
                to='devtools.runsession',
            ),
        ),
    ]
