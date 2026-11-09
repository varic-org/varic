from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ('devtools', '0181_hostwork_kind_worker_labels'),
    ]

    operations = [
        migrations.AddField(
            model_name='devtoolsmessage',
            name='stopped',
            field=models.BooleanField(default=False),
        ),
    ]
