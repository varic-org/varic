"""Drop the tables and columns only the ticket-built workstream used."""

from django.db import migrations


class Migration(migrations.Migration):

    dependencies = [
        ('devtools', '0211_workstream_approvals'),
    ]

    operations = [
        migrations.RemoveField(
            model_name='devtoolsmessage',
            name='extracted_ticket',
        ),
        migrations.RemoveField(
            model_name='devtoolsconversation',
            name='stream',
        ),
        migrations.RemoveField(
            model_name='devtoolsmessage',
            name='shape_miss',
        ),
        migrations.RemoveField(
            model_name='devtoolsticket',
            name='built_from_revision',
        ),
        migrations.RemoveField(
            model_name='devtoolsticket',
            name='plan_id',
        ),
        migrations.RemoveField(
            model_name='runsession',
            name='behind_count',
        ),
        migrations.RemoveField(
            model_name='runsession',
            name='branch_adopted_at',
        ),
        migrations.RemoveField(
            model_name='runsession',
            name='conflict_choice',
        ),
        migrations.RemoveField(
            model_name='runsession',
            name='conflict_detail',
        ),
        migrations.RemoveField(
            model_name='runsession',
            name='conflict_options',
        ),
        migrations.RemoveField(
            model_name='runsession',
            name='deliver_as',
        ),
        migrations.RemoveField(
            model_name='runsession',
            name='deliver_as_template',
        ),
        migrations.RemoveField(
            model_name='runsession',
            name='last_main_sha',
        ),
        migrations.RemoveField(
            model_name='runsession',
            name='merge_lease_expires_at',
        ),
        migrations.RemoveField(
            model_name='runsession',
            name='merge_note',
        ),
        migrations.RemoveField(
            model_name='runsession',
            name='merge_state',
        ),
        migrations.DeleteModel(
            name='DevToolsExtractedTicket',
        ),
        migrations.DeleteModel(
            name='DevToolsPlan',
        ),
    ]
