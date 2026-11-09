from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('devtools', '0038_dedupe_runner_tokens'),
    ]

    operations = [
        migrations.AddConstraint(
            model_name='runnertoken',
            constraint=models.UniqueConstraint(
                fields=['project'], name='one_runner_token_per_project'
            ),
        ),
    ]
