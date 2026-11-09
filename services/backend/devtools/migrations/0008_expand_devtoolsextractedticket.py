# Generated for GE-019: replace DevToolsExtractedTicket stub with full model

import django.db.models.deletion
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('devtools', '0007_devtoolsmessage_system_role'),
    ]

    operations = [
        # Remove the stub 'draft' field
        migrations.RemoveField(
            model_name='devtoolsextractedticket',
            name='draft',
        ),
        # Add vertical
        migrations.AddField(
            model_name='devtoolsextractedticket',
            name='vertical',
            field=models.CharField(max_length=50, default=''),
            preserve_default=False,
        ),
        # Add agent
        migrations.AddField(
            model_name='devtoolsextractedticket',
            name='agent',
            field=models.CharField(max_length=50, default=''),
            preserve_default=False,
        ),
        # Add type
        migrations.AddField(
            model_name='devtoolsextractedticket',
            name='type',
            field=models.CharField(max_length=20, default='feature'),
        ),
        # Add title
        migrations.AddField(
            model_name='devtoolsextractedticket',
            name='title',
            field=models.CharField(max_length=200, default=''),
            preserve_default=False,
        ),
        # Add what_to_do
        migrations.AddField(
            model_name='devtoolsextractedticket',
            name='what_to_do',
            field=models.TextField(default=''),
            preserve_default=False,
        ),
        # Add acceptance_criteria
        migrations.AddField(
            model_name='devtoolsextractedticket',
            name='acceptance_criteria',
            field=models.JSONField(default=list),
        ),
        # Add prerequisites
        migrations.AddField(
            model_name='devtoolsextractedticket',
            name='prerequisites',
            field=models.JSONField(default=list),
        ),
        # Add notes
        migrations.AddField(
            model_name='devtoolsextractedticket',
            name='notes',
            field=models.TextField(blank=True, default=''),
            preserve_default=False,
        ),
        # Add status with default 'draft'
        migrations.AddField(
            model_name='devtoolsextractedticket',
            name='status',
            field=models.CharField(
                max_length=20,
                choices=[('draft', 'draft'), ('converted', 'converted')],
                default='draft',
            ),
        ),
        # Add created_from_conversation_id
        migrations.AddField(
            model_name='devtoolsextractedticket',
            name='created_from_conversation_id',
            field=models.CharField(max_length=36, blank=True, default=''),
            preserve_default=False,
        ),
        # Add nullable OneToOneField to DevToolsTicket
        migrations.AddField(
            model_name='devtoolsextractedticket',
            name='actual_ticket',
            field=models.OneToOneField(
                blank=True,
                null=True,
                on_delete=django.db.models.deletion.SET_NULL,
                related_name='extracted_ticket',
                to='devtools.devtoolsticket',
            ),
        ),
    ]
