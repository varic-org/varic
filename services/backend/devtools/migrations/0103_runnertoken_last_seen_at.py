from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('devtools', '0102_extension_ledger'),
    ]

    operations = [
        migrations.AddField(
            model_name='runnertoken',
            name='last_seen_at',
            field=models.DateTimeField(blank=True, null=True),
        ),
    ]
