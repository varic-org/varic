import django.db.models.deletion
from django.conf import settings
from django.db import migrations, models


def drop_member_passes(apps, schema_editor):
    # Back to NOT NULL `host_work`: a member pass has none, so it cannot survive the reverse.
    apps.get_model('devtools', 'JobLlmToken').objects.filter(kind='member').delete()


class Migration(migrations.Migration):
    # The reverse deletes rows other tables point at, then alters the table: on Postgres that
    # is "pending trigger events" inside one transaction, so each step commits on its own.
    atomic = False

    dependencies = [
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
        ('devtools', '0169_workspace_ai_settings'),
    ]

    operations = [
        migrations.AlterField(
            model_name='jobllmtoken',
            name='host_work',
            field=models.ForeignKey(
                blank=True,
                null=True,
                on_delete=django.db.models.deletion.CASCADE,
                related_name='llm_tokens',
                to='devtools.hostwork',
            ),
        ),
        migrations.AddField(
            model_name='jobllmtoken',
            name='user',
            field=models.ForeignKey(
                blank=True,
                null=True,
                on_delete=django.db.models.deletion.CASCADE,
                related_name='+',
                to=settings.AUTH_USER_MODEL,
            ),
        ),
        migrations.AddField(
            model_name='jobllmtoken',
            name='kind',
            field=models.CharField(
                choices=[('job', 'Job'), ('member', 'Member')], default='job', max_length=8
            ),
        ),
        migrations.RunPython(migrations.RunPython.noop, drop_member_passes),
    ]
