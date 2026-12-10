from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ('devtools', '0191_setup_model_and_live_status'),
    ]

    operations = [
        migrations.AddField(
            model_name='project',
            name='branch_from',
            field=models.CharField(blank=True, default='', max_length=10),
        ),
        migrations.AddField(
            model_name='project',
            name='branch_confirmed_at',
            field=models.DateTimeField(blank=True, null=True),
        ),
    ]
