# Generated for the delivery_mode setting (PR vs branch-only).

from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('devtools', '0055_runsession_merge_note'),
    ]

    operations = [
        migrations.AddField(
            model_name='project',
            name='delivery_mode',
            field=models.CharField(choices=[('pr', 'Pull request'), ('branch', 'Branch only')], default='pr', max_length=10),
        ),
        migrations.AddField(
            model_name='run',
            name='delivery_mode',
            field=models.CharField(default='pr', max_length=10),
        ),
    ]
