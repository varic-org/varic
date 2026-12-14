from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ('devtools', '0194_agent_sources'),
    ]

    operations = [
        migrations.AddField(
            model_name='devtoolsmessage',
            name='context_tokens',
            field=models.PositiveIntegerField(blank=True, null=True),
        ),
        migrations.AddField(
            model_name='devtoolsmessage',
            name='prompt_overhead',
            field=models.PositiveIntegerField(blank=True, null=True),
        ),
    ]
