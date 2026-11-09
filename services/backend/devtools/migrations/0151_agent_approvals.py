"""Agent.approvals ('ask' | 'auto' | 'all') replaces the auto_approve switch: on becomes 'auto'."""

from django.db import migrations, models


def carry(apps, schema_editor):
    apps.get_model('devtools', 'Agent').objects.filter(auto_approve=True).update(approvals='auto')


class Migration(migrations.Migration):
    dependencies = [
        ('devtools', '0150_decision_model_auto_approve'),
    ]

    operations = [
        migrations.AddField(
            model_name='agent',
            name='approvals',
            field=models.CharField(default='ask', max_length=8),
        ),
        migrations.RunPython(carry, migrations.RunPython.noop),
        migrations.RemoveField(
            model_name='agent',
            name='auto_approve',
        ),
    ]
