"""`ProjectSiteOrigin.default_branch` blank means "follow the project".

It defaulted to the literal 'main' and no route could ever change it, while every reader
resolves `origin_row.default_branch or project.default_branch` — so the stored literal
outranked the project's real default. A project whose default branch is `develop` had the
panel header, the settings row and the picker's "default" tag all say `main`, while
`extension_resolve.branch_for('')` returned '' and the resolver read `develop`.

THE DATA STEP ONLY CLEARS ROWS THAT ARE PROVABLY WRONG — those whose stored 'main' differs
from their project's own default. Where the two already agree the row is not lying today, and
rewriting it would be changing stored data to buy nothing but a property nobody asked for.
Reversible in the sense that matters: `default_branch` is derived, never authored.
"""

from django.db import migrations, models


def follow_the_project(apps, schema_editor):
    ProjectSiteOrigin = apps.get_model('devtools', 'ProjectSiteOrigin')
    rows = ProjectSiteOrigin.objects.filter(default_branch='main').select_related('project')
    for row in rows.iterator():
        if (row.project.default_branch or 'main') != 'main':
            row.default_branch = ''
            row.save(update_fields=['default_branch'])


class Migration(migrations.Migration):
    dependencies = [('devtools', '0100_extensionbuild_searched_branch')]

    operations = [
        migrations.AlterField(
            model_name='projectsiteorigin',
            name='default_branch',
            field=models.CharField(blank=True, default='', max_length=200),
        ),
        migrations.RunPython(follow_the_project, migrations.RunPython.noop),
    ]
