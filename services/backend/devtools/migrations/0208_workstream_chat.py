from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [('devtools', '0207_project_repository')]

    operations = [
        migrations.AddField(
            model_name='agentturn',
            name='checkpoint',
            field=models.JSONField(blank=True, default=dict),
        ),
        migrations.AddField(
            model_name='runsession',
            name='build_session',
            field=models.PositiveIntegerField(blank=True, null=True),
        ),
    ]
