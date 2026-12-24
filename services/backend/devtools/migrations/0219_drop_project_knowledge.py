"""The project Knowledge entries are dropped, table and rows.

Forward-only: the rows cannot be rebuilt from what remains.
"""

from django.db import migrations


class Migration(migrations.Migration):
    dependencies = [
        ('devtools', '0218_rules_in_a_file'),
    ]

    operations = [
        migrations.DeleteModel(name='ProjectKnowledge'),
    ]
