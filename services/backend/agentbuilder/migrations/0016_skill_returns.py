from django.db import migrations, models


class Migration(migrations.Migration):
    """`Skill.returns` — the declared output shape, mirroring the local plane's v29
    column. `default_skills.py` here has carried a `'returns'` key since the lens
    rebuild and `ensure_default_skills` dropped it on the floor, because there was
    nowhere to put it."""

    dependencies = [('agentbuilder', '0015_alter_workflowrun_status')]

    operations = [
        migrations.AddField(
            model_name='skill',
            name='returns',
            field=models.JSONField(blank=True, default=list),
        ),
    ]
