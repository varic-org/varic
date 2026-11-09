# Verticals removal + lane-scoped ticket identity (docs/private/VERTICALS_TO_KNOWLEDGE_PLAN.md).
#
# Verticals were a manually-curated, stale-prone taxonomy that duplicated what Streams
# already express. D1 deletes them outright rather than hiding the shell; D11 takes a
# one-off `dumpdata devtools.DevToolsAgent` backup instead of a content migration.
#
# DESTRUCTIVE ON PURPOSE and non-reversible: zero external users, so there is no data to
# preserve. DevToolsTicket.vertical, DevToolsExtractedTicket.vertical,
# DevToolsConversation.selected_vertical and the whole DevToolsAgent table go.
#
# The two counters are the replacement for the racy per-prefix max-scan that used to
# allocate ticket ids: a lane's counter row IS its allocation lock (§2.1), so ids come out
# dense and gap-free per lane — S{run_session.pk}-NNN for a stream, G{project.pk}-NNN for
# General. Existing ids (GE-001…) are left alone (D12); only new rows use the new format.
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('devtools', '0086_cross_vendor_harnesses'),
    ]

    operations = [
        migrations.AddField(
            model_name='runsession',
            name='ticket_seq',
            field=models.PositiveIntegerField(default=0),
        ),
        migrations.AddField(
            model_name='project',
            name='general_ticket_seq',
            field=models.PositiveIntegerField(default=0),
        ),
        migrations.AddField(
            model_name='devtoolsticket',
            name='domain_tag',
            field=models.CharField(blank=True, default='', max_length=30),
        ),
        migrations.AlterField(
            model_name='devtoolsticket',
            name='agent',
            field=models.CharField(blank=True, default='', max_length=50),
        ),
        migrations.AlterField(
            model_name='devtoolsextractedticket',
            name='agent',
            field=models.CharField(blank=True, default='', max_length=50),
        ),
        # The FK first — DeleteModel below cannot drop a table another table points at.
        migrations.RemoveField(
            model_name='devtoolsconversation',
            name='selected_vertical',
        ),
        migrations.RemoveField(
            model_name='devtoolsticket',
            name='vertical',
        ),
        migrations.RemoveField(
            model_name='devtoolsextractedticket',
            name='vertical',
        ),
        migrations.DeleteModel(
            name='DevToolsAgent',
        ),
    ]
