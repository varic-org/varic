# Multi-page twins (clickable-twin P2): DevToolsPreviewSession.screens — per-PAGE
# renders keyed by screen name. Mirrors the orchestrator sqlite v18 column.
#
# ⚠ NUMBERING COLLISION NOTE: unmerged PR #233 (send-logs) carries its own 0070
# (0070_feedback_logs) on its branch, also depending on 0069. Whichever of #233 /
# clickable-twin-P2 merges SECOND needs a trivial `manage.py makemigrations --merge`
# to reconcile the two 0070 leaves. Deliberately NOT pre-solved here.

from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('devtools', '0069_rulebook_responsive_profile'),
    ]

    operations = [
        migrations.AddField(
            model_name='devtoolspreviewsession',
            name='screens',
            field=models.JSONField(blank=True, default=dict),
        ),
    ]
