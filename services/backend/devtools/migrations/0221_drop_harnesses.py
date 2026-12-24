"""The harness table and the columns that pointed at it go: `model` holds the choice."""

from django.db import migrations


class Migration(migrations.Migration):
    dependencies = [('devtools', '0220_project_and_workspace_model')]

    operations = [
        migrations.RemoveField(model_name='project', name='harness'),
        migrations.RemoveField(model_name='project', name='intelligence_level'),
        migrations.RemoveField(model_name='workspace', name='harness'),
        migrations.DeleteModel(name='DevToolsHarness'),
    ]
