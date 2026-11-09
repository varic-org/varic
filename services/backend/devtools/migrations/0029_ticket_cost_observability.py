from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('devtools', '0028_ticket_status_choices'),
    ]

    operations = [
        migrations.AddField(
            model_name='devtoolsticket',
            name='last_cost_usd',
            field=models.FloatField(blank=True, null=True),
        ),
        migrations.AddField(
            model_name='devtoolsticket',
            name='last_turns',
            field=models.IntegerField(blank=True, null=True),
        ),
    ]
