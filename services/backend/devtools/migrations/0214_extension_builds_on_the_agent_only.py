"""An extension build is the Extension builder agent's run and nothing else.

A build still in flight on a ticket is failed with the reason, and its marks that never
got an outcome say so. A mark recorded as applied reads placed; one recorded as asked or
skipped reads could not place, with its note as the reason. The columns and the table only
the ticket path and the resolver wrote are dropped.

No reverse: the dropped columns held nothing a build reads.
"""

from django.db import migrations, models

ENDED = 'This build was still running when Varic was updated. Press Build again.'
UNREPORTED = 'the build did not finish'


def forwards(apps, schema_editor):
    from django.db.models import F
    from django.utils import timezone

    ExtensionBuild = apps.get_model('devtools', 'ExtensionBuild')
    ExtensionVerdict = apps.get_model('devtools', 'ExtensionVerdict')

    now = timezone.now()
    old = ExtensionBuild.objects.filter(
        status__in=('accepted', 'running'), stream__isnull=False
    ).values_list('id', flat=True)
    ids = list(old)
    ExtensionVerdict.objects.filter(build_id__in=ids, decision='pending').update(
        decision='no_outcome', outcome_reason=UNREPORTED, updated_at=now
    )
    ExtensionBuild.objects.filter(id__in=ids).update(
        status='failed', failure_reason=ENDED, updated_at=now
    )

    ExtensionVerdict.objects.filter(decision__in=('applied', 'applied_flagged')).update(
        decision='placed'
    )
    unplaced = ExtensionVerdict.objects.filter(decision__in=('asked', 'skipped'))
    unplaced.filter(outcome_reason='').update(outcome_reason=F('note'))
    unplaced.update(decision='could_not_place')


class Migration(migrations.Migration):
    atomic = False

    dependencies = [
        ('devtools', '0213_extension_build_on_agent'),
    ]

    operations = [
        migrations.RunPython(forwards, migrations.RunPython.noop),
        migrations.RemoveField(
            model_name='extensionbuild',
            name='searched_branch',
        ),
        migrations.RemoveField(
            model_name='extensionbuild',
            name='stream',
        ),
        migrations.RemoveField(
            model_name='extensionverdict',
            name='band_action',
        ),
        migrations.RemoveField(
            model_name='extensionverdict',
            name='candidates',
        ),
        migrations.RemoveField(
            model_name='extensionverdict',
            name='evidence_class',
        ),
        migrations.RemoveField(
            model_name='extensionverdict',
            name='evidence_reasons',
        ),
        migrations.RemoveField(
            model_name='extensionverdict',
            name='file_path',
        ),
        migrations.RemoveField(
            model_name='extensionverdict',
            name='human_agreed',
        ),
        migrations.RemoveField(
            model_name='extensionverdict',
            name='line',
        ),
        migrations.RemoveField(
            model_name='extensionverdict',
            name='location_kind',
        ),
        migrations.RemoveField(
            model_name='extensionverdict',
            name='model_class_report',
        ),
        migrations.RemoveField(
            model_name='extensionverdict',
            name='model_confidence',
        ),
        migrations.RemoveField(
            model_name='extensionverdict',
            name='model_downgraded',
        ),
        migrations.RemoveField(
            model_name='extensionverdict',
            name='note',
        ),
        migrations.RemoveField(
            model_name='extensionverdict',
            name='pr_merged',
        ),
        migrations.RemoveField(
            model_name='extensionverdict',
            name='question_asked',
        ),
        migrations.RemoveField(
            model_name='extensionverdict',
            name='refusal_reason',
        ),
        migrations.RemoveField(
            model_name='extensionverdict',
            name='refused',
        ),
        migrations.RemoveField(
            model_name='extensionverdict',
            name='saw_images',
        ),
        migrations.RemoveField(
            model_name='extensionverdict',
            name='signals',
        ),
        migrations.RemoveField(
            model_name='extensionverdict',
            name='steps',
        ),
        migrations.RemoveField(
            model_name='extensionverdict',
            name='target_id',
        ),
        migrations.RemoveField(
            model_name='extensionverdict',
            name='ticket_id',
        ),
        migrations.RemoveField(
            model_name='extensionverdict',
            name='tool_calls',
        ),
        migrations.AlterField(
            model_name='extensionverdict',
            name='decision',
            field=models.CharField(choices=[('pending', 'Queued — the run has not reported yet'), ('placed', 'Placed — a commit carries this mark'), ('could_not_place', 'Could not place'), ('no_outcome', 'No outcome reported')], max_length=20),
        ),
        migrations.DeleteModel(
            name='ExtensionQuestion',
        ),
    ]
