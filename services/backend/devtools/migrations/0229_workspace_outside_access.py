"""Who agents answer from outside the app: anyone (every workspace today) or members only."""

from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ('devtools', '0228_drop_agentusage_invoker'),
    ]

    operations = [
        migrations.AddField(
            model_name='workspace',
            name='outside_access',
            field=models.CharField(
                choices=[
                    ('anyone', 'Anyone who can reach the agent'),
                    ('members', 'Only Varic members'),
                ],
                db_default='anyone',
                default='anyone',
                max_length=8,
            ),
        ),
    ]
