from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('devtools', '0030_run_session'),
    ]

    operations = [
        migrations.AddField(
            model_name='devtoolsticket',
            name='last_run_note',
            field=models.CharField(blank=True, default='', max_length=300),
        ),
    ]
