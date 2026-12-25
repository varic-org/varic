"""A connection can be limited to chosen people: its `access`, a grant per member or agent, and
who started a workflow run by hand (the person a run reads a limited connection as)."""

import django.db.models.deletion
from django.conf import settings
from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ('agentbuilder', '0032_workflows_without_defaults'),
        ('devtools', '0218_rules_in_a_file'),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.AddField(
            model_name='connection',
            name='access',
            field=models.CharField(
                choices=[('everyone', 'Everyone'), ('restricted', 'Restricted')],
                db_default='everyone',
                default='everyone',
                max_length=12,
            ),
        ),
        migrations.AddField(
            model_name='workflowrun',
            name='started_by',
            field=models.ForeignKey(
                blank=True,
                null=True,
                on_delete=django.db.models.deletion.SET_NULL,
                related_name='+',
                to=settings.AUTH_USER_MODEL,
            ),
        ),
        migrations.CreateModel(
            name='ConnectionGrant',
            fields=[
                (
                    'id',
                    models.BigAutoField(
                        auto_created=True, primary_key=True, serialize=False, verbose_name='ID'
                    ),
                ),
                ('created_at', models.DateTimeField(auto_now_add=True)),
                ('updated_at', models.DateTimeField(auto_now=True)),
                (
                    'connection',
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.CASCADE,
                        related_name='grants',
                        to='agentbuilder.connection',
                    ),
                ),
                (
                    'granted_by',
                    models.ForeignKey(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.SET_NULL,
                        related_name='+',
                        to=settings.AUTH_USER_MODEL,
                    ),
                ),
                (
                    'membership',
                    models.ForeignKey(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.CASCADE,
                        related_name='connection_grants',
                        to='devtools.workspacemembership',
                    ),
                ),
                (
                    'agent',
                    models.ForeignKey(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.CASCADE,
                        related_name='connection_grants',
                        to='devtools.agent',
                    ),
                ),
            ],
            options={
                'constraints': [
                    models.UniqueConstraint(
                        fields=('connection', 'membership'), name='one_grant_per_connection_member'
                    ),
                    models.UniqueConstraint(
                        condition=models.Q(('agent__isnull', False)),
                        fields=('connection', 'agent'),
                        name='one_grant_per_connection_agent',
                    ),
                    models.CheckConstraint(
                        condition=models.Q(
                            models.Q(('agent__isnull', True), ('membership__isnull', False)),
                            models.Q(('agent__isnull', False), ('membership__isnull', True)),
                            _connector='OR',
                        ),
                        name='grant_to_member_or_agent',
                    ),
                ],
            },
        ),
    ]
