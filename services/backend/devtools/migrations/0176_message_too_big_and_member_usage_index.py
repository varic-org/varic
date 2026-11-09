"""A landing chat's message too big to ever sync is marked so (`chat_sync`) and stops holding
its chat behind; a member's daily cap reads one day of their usage through an index
(`llm_tokens.counted`), not their whole history.
"""

from django.conf import settings
from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ('devtools', '0175_chat_sync_ids_at_birth'),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.AddField(
            model_name='devtoolsmessage',
            name='too_big',
            field=models.BooleanField(default=False),
        ),
        migrations.AddIndex(
            model_name='llmproxyusage',
            index=models.Index(
                fields=['user', 'workspace', 'created_at'], name='llmusage_member_day'
            ),
        ),
    ]
