"""FB-27 Phase 4: a stream's work branch can change hands after creation.

Additive and nullable. NULL means "never adopted", which is the true statement about every
row that predates this field — deliberately no backfill: stamping `created_at` on existing
user-owned streams would claim varic minted branches the user nominated themselves, and that
is exactly the fact the reversal rule reads.
"""

from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('devtools', '0106_naming_templates'),
    ]

    operations = [
        migrations.AddField(
            model_name='runsession',
            name='branch_adopted_at',
            field=models.DateTimeField(blank=True, null=True),
        ),
    ]
