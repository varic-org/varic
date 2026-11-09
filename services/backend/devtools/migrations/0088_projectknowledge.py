# Knowledge base v1 — per-project product intent (docs/private/VERTICALS_TO_KNOWLEDGE_PLAN.md §2.4).
#
# The replacement for what verticals were reaching for and never delivered: a maintainer-owned,
# maintainer-visible home for product intent. Unlike verticals it is capped in code
# (knowledge.py: KB_MAX_ENTRIES / KB_MAX_INJECT_CHARS) so it cannot rot into unread noise.
#
# RunJob.injected_context is the other half of the deal: always-inject (D7) is only
# defensible if every run records exactly which entries and lessons reached its prompt.
from django.conf import settings
from django.db import migrations, models
import django.db.models.deletion


class Migration(migrations.Migration):

    dependencies = [
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
        ('devtools', '0087_verticals_removal'),
    ]

    operations = [
        migrations.AddField(
            model_name='runjob',
            name='injected_context',
            field=models.JSONField(default=dict),
        ),
        migrations.CreateModel(
            name='ProjectKnowledge',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('created_at', models.DateTimeField(auto_now_add=True)),
                ('updated_at', models.DateTimeField(auto_now=True)),
                ('text', models.CharField(max_length=300)),
                ('status', models.CharField(choices=[('blessed', 'Blessed'), ('proposed', 'Proposed'), ('retired', 'Retired')], default='blessed', max_length=10)),
                ('provenance', models.CharField(default='maintainer', max_length=120)),
                ('position', models.PositiveIntegerField(default=0)),
                ('owner', models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name='+', to=settings.AUTH_USER_MODEL)),
                ('project', models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name='knowledge', to='devtools.project')),
            ],
            options={
                'verbose_name_plural': 'project knowledge',
                'ordering': ['position', 'id'],
            },
        ),
    ]
