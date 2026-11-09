import django.db.models.deletion
from django.conf import settings
from django.db import migrations, models


def backfill_owner(apps, schema_editor):
    User = apps.get_model('auth', 'User')
    DevToolsTicket = apps.get_model('devtools', 'DevToolsTicket')
    DevToolsConversation = apps.get_model('devtools', 'DevToolsConversation')
    DevToolsAgent = apps.get_model('devtools', 'DevToolsAgent')

    bootstrap_user = User.objects.filter(is_superuser=True).order_by('pk').first()
    if not bootstrap_user:
        bootstrap_user = User.objects.order_by('pk').first()

    if bootstrap_user:
        DevToolsTicket.objects.all().update(owner=bootstrap_user)
        DevToolsConversation.objects.all().update(owner=bootstrap_user)
        DevToolsAgent.objects.all().update(owner=bootstrap_user)


class Migration(migrations.Migration):

    dependencies = [
        ('devtools', '0014_devtoolsmessage_token_cost_fields'),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        # Step 1: Add owner as nullable on all 3 models
        migrations.AddField(
            model_name='devtoolsticket',
            name='owner',
            field=models.ForeignKey(
                blank=True,
                null=True,
                on_delete=django.db.models.deletion.CASCADE,
                related_name='owned_tickets',
                to=settings.AUTH_USER_MODEL,
            ),
        ),
        migrations.AddField(
            model_name='devtoolsconversation',
            name='owner',
            field=models.ForeignKey(
                blank=True,
                null=True,
                on_delete=django.db.models.deletion.CASCADE,
                related_name='owned_conversations',
                to=settings.AUTH_USER_MODEL,
            ),
        ),
        migrations.AddField(
            model_name='devtoolsagent',
            name='owner',
            field=models.ForeignKey(
                blank=True,
                null=True,
                on_delete=django.db.models.deletion.CASCADE,
                related_name='owned_agents',
                to=settings.AUTH_USER_MODEL,
            ),
        ),
        # Step 2: Backfill existing rows to bootstrap user
        migrations.RunPython(backfill_owner, migrations.RunPython.noop),
        # Step 3: Make owner non-null
        migrations.AlterField(
            model_name='devtoolsticket',
            name='owner',
            field=models.ForeignKey(
                on_delete=django.db.models.deletion.CASCADE,
                related_name='owned_tickets',
                to=settings.AUTH_USER_MODEL,
            ),
        ),
        migrations.AlterField(
            model_name='devtoolsconversation',
            name='owner',
            field=models.ForeignKey(
                on_delete=django.db.models.deletion.CASCADE,
                related_name='owned_conversations',
                to=settings.AUTH_USER_MODEL,
            ),
        ),
        migrations.AlterField(
            model_name='devtoolsagent',
            name='owner',
            field=models.ForeignKey(
                on_delete=django.db.models.deletion.CASCADE,
                related_name='owned_agents',
                to=settings.AUTH_USER_MODEL,
            ),
        ),
    ]
