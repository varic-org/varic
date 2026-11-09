from django.db import migrations, transaction

from devtools.runner_dedupe import dedupe_runner_tokens


def dedupe(apps, schema_editor):
    RunnerToken = apps.get_model('devtools', 'RunnerToken')
    with transaction.atomic():
        dedupe_runner_tokens(RunnerToken)


class Migration(migrations.Migration):

    dependencies = [
        ('devtools', '0037_runner_instance_retry_fields'),
    ]

    operations = [
        migrations.RunPython(dedupe, reverse_code=migrations.RunPython.noop),
    ]
