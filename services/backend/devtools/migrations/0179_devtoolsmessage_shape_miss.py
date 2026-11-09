from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ('devtools', '0178_workspacecredential_harness'),
    ]

    operations = [
        migrations.AddField(
            model_name='devtoolsmessage',
            name='shape_miss',
            field=models.JSONField(blank=True, default=None, null=True),
        ),
    ]
