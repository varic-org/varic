from django.db import migrations


class Migration(migrations.Migration):
    """#1216 and #1225 each added a 0198 in parallel; this joins the two leaves."""

    dependencies = [
        ('devtools', '0198_issue_keys'),
        ('devtools', '0198_workerhost_allow_digest'),
    ]

    operations = []
