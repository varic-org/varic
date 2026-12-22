from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [('devtools', '0208_workstream_chat')]

    operations = [
        migrations.AddField(
            model_name='runsession',
            name='shipped_sha',
            field=models.CharField(blank=True, default='', max_length=40),
        ),
        migrations.AddField(
            model_name='runsession',
            name='shipped_at',
            field=models.DateTimeField(blank=True, null=True),
        ),
    ]
