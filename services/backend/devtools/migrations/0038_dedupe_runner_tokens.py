from django.db import migrations, transaction
from django.db.models import Count


def dedupe(apps, schema_editor):
    RunnerToken = apps.get_model('devtools', 'RunnerToken')
    with transaction.atomic():
        # Each project keeps its lowest-id token.
        dup = (
            RunnerToken.objects.values('project_id')
            .annotate(n=Count('id'))
            .filter(n__gt=1)
            .values_list('project_id', flat=True)
        )
        for project_id in dup:
            ids = list(
                RunnerToken.objects.filter(project_id=project_id)
                .order_by('id')
                .values_list('id', flat=True)
            )
            RunnerToken.objects.filter(id__in=ids[1:]).delete()


class Migration(migrations.Migration):

    dependencies = [
        ('devtools', '0037_runner_instance_retry_fields'),
    ]

    operations = [
        migrations.RunPython(dedupe, reverse_code=migrations.RunPython.noop),
    ]
