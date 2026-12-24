"""Each project's rules move into its rules.md (`devtools/rules_file.py`); the columns go."""

from django.db import migrations


def to_files(apps, schema_editor):
    from devtools import rules_file

    ProjectRulebook = apps.get_model('devtools', 'ProjectRulebook')
    for project_id, scanned, own in ProjectRulebook.objects.values_list(
        'project_id', 'system_md', 'user_md'
    ):
        text = '\n\n'.join(part.strip() for part in (scanned, own) if (part or '').strip())
        if text and not rules_file.read(project_id):
            rules_file.write(project_id, text)


class Migration(migrations.Migration):
    dependencies = [('devtools', '0217_drop_tickets_and_runner')]

    operations = [
        migrations.RunPython(to_files, migrations.RunPython.noop),
        *[
            migrations.RemoveField(model_name='projectrulebook', name=name)
            for name in (
                'system_md',
                'user_md',
                'export_cache',
                'export_hash',
                'export_rendered_at',
                'responsive_profile',
            )
        ],
    ]
