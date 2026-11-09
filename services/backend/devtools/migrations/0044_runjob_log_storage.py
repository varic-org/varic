"""Externalize RunJob logs: add log_uri / log_size_bytes / log_stored_at.

Additive + nullable — safe and fast (no table rewrite, no backfill here). The
actual backfill of existing log_text runs via the `backfill_job_logs` management
command post-deploy; log_text is retained as a read-fallback.
"""
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('devtools', '0043_rulebook_scan_beat'),
    ]

    operations = [
        migrations.AddField(
            model_name='runjob',
            name='log_uri',
            field=models.CharField(blank=True, default='', max_length=1024),
        ),
        migrations.AddField(
            model_name='runjob',
            name='log_size_bytes',
            field=models.PositiveIntegerField(blank=True, null=True),
        ),
        migrations.AddField(
            model_name='runjob',
            name='log_stored_at',
            field=models.DateTimeField(blank=True, null=True),
        ),
    ]
