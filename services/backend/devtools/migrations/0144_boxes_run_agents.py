"""Boxes on the stock kinds also run agent turns: a cloud project's agents run on its box, and a
box minted before agents existed would otherwise refuse every turn by name. A hand-narrowed list
is the operator's and is left alone."""

from django.db import migrations

STOCK = ['setup', 'tickets', 'rulebook_scan']


def widen(apps, schema_editor):
    WorkerHost = apps.get_model('devtools', 'WorkerHost')
    for host in WorkerHost.objects.all():
        if list(host.work_kinds or []) == STOCK:
            host.work_kinds = [*STOCK, 'agents']
            host.save(update_fields=['work_kinds'])


def narrow(apps, schema_editor):
    WorkerHost = apps.get_model('devtools', 'WorkerHost')
    for host in WorkerHost.objects.all():
        if list(host.work_kinds or []) == [*STOCK, 'agents']:
            host.work_kinds = STOCK
            host.save(update_fields=['work_kinds'])


class Migration(migrations.Migration):
    dependencies = [('devtools', '0143_agent_slack_proactive')]
    operations = [migrations.RunPython(widen, reverse_code=narrow)]
