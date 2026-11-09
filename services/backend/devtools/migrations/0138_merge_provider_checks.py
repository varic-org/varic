"""The merge point for the two leaves the agents branch met on main: `provider_checks` (AI
providers) and the box/fleet chain ending at `0137_delete_fleet`. No operations."""

from django.db import migrations


class Migration(migrations.Migration):
    dependencies = [
        ('devtools', '0127_projectcredential_provider_checks'),
        ('devtools', '0137_delete_fleet'),
    ]

    operations = []
