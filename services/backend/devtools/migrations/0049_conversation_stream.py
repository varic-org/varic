# Streams: per-stream chat. DevToolsConversation.stream FK (NULL = General).
# See docs/private/STREAMS_PLAN.md. Additive + nullable — existing conversations get stream=NULL
# (General), exactly today's behavior.

from django.db import migrations, models
import django.db.models.deletion


class Migration(migrations.Migration):

    dependencies = [
        ('devtools', '0048_stream_merge_state'),
    ]

    operations = [
        migrations.AddField(
            model_name='devtoolsconversation',
            name='stream',
            field=models.ForeignKey(
                blank=True,
                null=True,
                on_delete=django.db.models.deletion.SET_NULL,
                related_name='conversations',
                to='devtools.runsession',
            ),
        ),
    ]
