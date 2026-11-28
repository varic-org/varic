"""Its own migration: Postgres refuses a schema change in the transaction that just moved the
rows (0186)."""

from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [('devtools', '0186_agent_events_from_turns')]

    operations = [
        migrations.AddConstraint(
            model_name='agentturn',
            constraint=models.UniqueConstraint(
                condition=models.Q(status__in=['queued', 'running']),
                fields=('agent', 'session'),
                name='one_active_turn_per_chat',
            ),
        ),
    ]
