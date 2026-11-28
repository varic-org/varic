from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ('devtools', '0182_devtoolsmessage_stopped'),
    ]

    operations = [
        migrations.AddField(
            model_name='agent',
            name='workdir',
            field=models.CharField(blank=True, default='', max_length=1024),
        ),
    ]
