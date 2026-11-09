from django.db import migrations, models


class Migration(migrations.Migration):
    """`Connection.enabled` — turning a connection off without destroying its secret.

    A SECOND AXIS, not another state. Every existing row defaults to True, which is
    byte-identical to the behaviour before this column existed: nothing was off, because
    nothing could be. Mirrors the local plane's schema v32.
    """

    dependencies = [('agentbuilder', '0016_skill_returns')]

    operations = [
        migrations.AddField(
            model_name='connection',
            name='enabled',
            field=models.BooleanField(default=True),
        ),
    ]
