"""Drop the M0 agent-era tables: `AgentDefinition`, `AgentRun`, `AgentRunJob`, `Proposal`.

Nothing has read or written them since the legacy /api/agent surface and its engine went
(#790); workflows and `devtools.Agent` replaced them. `Proposal` goes with `AgentRun`: its
only parent.

IRREVERSIBLE FOR DATA. Reversing recreates EMPTY tables.
"""

from django.db import migrations


class Migration(migrations.Migration):
    dependencies = [
        ('agentbuilder', '0019_seeded_steps_name_tiers'),
    ]

    operations = [
        migrations.DeleteModel(name='Proposal'),
        migrations.DeleteModel(name='AgentRunJob'),
        migrations.DeleteModel(name='AgentRun'),
        migrations.DeleteModel(name='AgentDefinition'),
    ]
