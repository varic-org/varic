# Chat modes v1 slice 2 (docs/private/CHAT_MODES_V1_PLAN.md §6/§7) — the cloud plan row plus the
# two Build-provenance columns on DevToolsTicket.
#
# DEPLOY ORDER IS PART OF THE DESIGN (council precondition #4): this migration must be
# APPLIED BEFORE the desktop OTA that starts sending `plan_id`. Additive and defaulted in
# both directions, so the ordering is a correctness rule rather than an availability one —
# an unmigrated backend receiving `plan_id` would 404 the plan lookup (loud) rather than
# create provenance-less tickets that claim a plan (silent).
#
# Runner-relevant (CLAUDE.md sync rule): the claim payload gains `plan_block`, rendered from
# DevToolsPlan.built_content. See docs/RUNNER_SETUP.md.

import django.db.models.deletion
from django.conf import settings
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('devtools', '0093_purge_deleted_projects_schedule'),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.AddField(
            model_name='devtoolsticket',
            name='built_from_revision',
            field=models.IntegerField(blank=True, null=True),
        ),
        migrations.AddField(
            model_name='devtoolsticket',
            name='plan_id',
            field=models.CharField(blank=True, default='', max_length=64),
        ),
        migrations.CreateModel(
            name='DevToolsPlan',
            fields=[
                ('created_at', models.DateTimeField(auto_now_add=True)),
                ('updated_at', models.DateTimeField(auto_now=True)),
                ('message_id', models.CharField(max_length=64, primary_key=True, serialize=False)),
                ('title', models.CharField(blank=True, default='', max_length=200)),
                ('content', models.TextField(blank=True, default='')),
                ('revision', models.IntegerField(default=1)),
                ('path', models.CharField(blank=True, default=None, max_length=500, null=True)),
                ('built_at', models.DateTimeField(blank=True, null=True)),
                ('built_content', models.TextField(blank=True, default='')),
                ('built_revision', models.IntegerField(blank=True, null=True)),
                ('conversation', models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name='plans', to='devtools.devtoolsconversation')),
                ('project', models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name='plans', to='devtools.project')),
                ('updated_by', models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.SET_NULL, related_name='+', to=settings.AUTH_USER_MODEL)),
            ],
            options={
                'ordering': ['created_at', 'message_id'],
            },
        ),
    ]
