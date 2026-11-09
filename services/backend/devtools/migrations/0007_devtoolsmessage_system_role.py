# Generated for GE-018: add system role and extracted_ticket FK to DevToolsMessage

import uuid

import django.db.models.deletion
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('devtools', '0006_compaction_log'),
    ]

    operations = [
        # 1. Create the DevToolsExtractedTicket stub table
        migrations.CreateModel(
            name='DevToolsExtractedTicket',
            fields=[
                ('created_at', models.DateTimeField(auto_now_add=True)),
                ('updated_at', models.DateTimeField(auto_now=True)),
                ('id', models.UUIDField(default=uuid.uuid4, editable=False, primary_key=True, serialize=False)),
                ('draft', models.JSONField(default=dict)),
            ],
            options={
                'verbose_name_plural': 'extracted tickets',
                'ordering': ['-created_at'],
            },
        ),
        # 2. Widen role choices to include 'system'
        migrations.AlterField(
            model_name='devtoolsmessage',
            name='role',
            field=models.CharField(
                choices=[
                    ('user', 'user'),
                    ('assistant', 'assistant'),
                    ('system', 'system'),
                ],
                max_length=10,
            ),
        ),
        # 3. Add nullable FK from DevToolsMessage to DevToolsExtractedTicket
        migrations.AddField(
            model_name='devtoolsmessage',
            name='extracted_ticket',
            field=models.ForeignKey(
                blank=True,
                null=True,
                on_delete=django.db.models.deletion.SET_NULL,
                related_name='messages',
                to='devtools.devtoolsextractedticket',
            ),
        ),
    ]
