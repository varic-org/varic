"""When an outside person was last told they can't ask, per thread: kept on the row so every worker
process sees it (`outside_access`)."""

from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ('devtools', '0229_workspace_outside_access'),
    ]

    operations = [
        migrations.AddField(
            model_name='outsideperson',
            name='told',
            field=models.JSONField(blank=True, default=dict),
        ),
    ]
