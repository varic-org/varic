from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [('devtools', '0210_workstream_ship_pr')]

    operations = [
        migrations.AddField(
            model_name='runsession',
            name='build_approvals',
            field=models.CharField(blank=True, default='', max_length=10),
        ),
    ]
