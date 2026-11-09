"""`Proposal` gains the `executing` decision and what goes with it (`claimed_at`,
`last_error`, `reset_at`, `reset_by`): an approval now runs its action OUTSIDE any
transaction (`engine.approve_proposal`). Every column is nullable or carries a database
default, so the release still serving while a deploy migrates keeps inserting rows; the
`decision` change is to its choices only and alters no column.
"""

import django.db.models.deletion
from django.conf import settings
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('agentbuilder', '0017_connection_enabled'),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.AddField(
            model_name='proposal',
            name='claimed_at',
            field=models.DateTimeField(blank=True, null=True),
        ),
        migrations.AddField(
            model_name='proposal',
            name='last_error',
            field=models.TextField(blank=True, db_default='', default=''),
        ),
        migrations.AddField(
            model_name='proposal',
            name='reset_at',
            field=models.DateTimeField(blank=True, null=True),
        ),
        migrations.AddField(
            model_name='proposal',
            name='reset_by',
            field=models.ForeignKey(
                blank=True,
                db_index=False,
                null=True,
                on_delete=django.db.models.deletion.SET_NULL,
                related_name='agent_proposal_resets',
                to=settings.AUTH_USER_MODEL,
            ),
        ),
        migrations.AlterField(
            model_name='proposal',
            name='decision',
            field=models.CharField(
                choices=[
                    ('pending', 'Pending'),
                    ('approved', 'Approved'),
                    ('rejected', 'Rejected'),
                    ('edited', 'Edited'),
                    ('executing', 'Executing'),
                ],
                default='pending',
                max_length=10,
            ),
        ),
    ]
