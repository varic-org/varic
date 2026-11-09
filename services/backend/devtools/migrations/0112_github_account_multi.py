"""D2 answered: a person may hold SEVERAL GitHub grants, not one.

`user` stops being one-to-one, which is purely the DROP of a unique index — every existing
row already has a distinct user, so the new `(user, account_login)` uniqueness holds over
them without a data migration. `connect_id` lands blank on the rows that predate it, which
is the honest value: no surface in this session authorized them.
"""

import django.db.models.deletion
from django.conf import settings
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('devtools', '0111_github_account'),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.AlterField(
            model_name='githubaccount',
            name='user',
            field=models.ForeignKey(
                on_delete=django.db.models.deletion.CASCADE,
                related_name='github_accounts',
                to=settings.AUTH_USER_MODEL,
            ),
        ),
        migrations.AddField(
            model_name='githubaccount',
            name='connect_id',
            field=models.CharField(blank=True, db_index=True, max_length=64),
        ),
        migrations.AddConstraint(
            model_name='githubaccount',
            constraint=models.UniqueConstraint(
                fields=('user', 'account_login'), name='uniq_github_account_per_user'
            ),
        ),
    ]
