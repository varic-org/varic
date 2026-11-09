from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('devtools', '0013_devtoolsconversation_pinned'),
    ]

    operations = [
        migrations.AddField(
            model_name='devtoolsmessage',
            name='tokens_input',
            field=models.PositiveIntegerField(blank=True, null=True),
        ),
        migrations.AddField(
            model_name='devtoolsmessage',
            name='tokens_output',
            field=models.PositiveIntegerField(blank=True, null=True),
        ),
        migrations.AddField(
            model_name='devtoolsmessage',
            name='cost_usd',
            field=models.DecimalField(blank=True, decimal_places=8, max_digits=12, null=True),
        ),
        migrations.AddField(
            model_name='devtoolsmessage',
            name='model_used',
            field=models.CharField(blank=True, max_length=100, null=True),
        ),
    ]
