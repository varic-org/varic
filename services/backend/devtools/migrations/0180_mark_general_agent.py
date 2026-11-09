from django.db import migrations

# The ready-to-chat General an install already made (`agents_here.ensure_general`), by its exact
# name and words: marked so the project card leaves it off its agents line, like a new one.
INSTRUCTIONS = 'You are a helpful assistant for this project. Answer questions, and read its files when that helps.'


def mark(apps, schema_editor):
    Agent = apps.get_model('devtools', 'Agent')
    Agent.objects.filter(name='General', template='', instructions=INSTRUCTIONS).update(
        template='general'
    )


class Migration(migrations.Migration):
    dependencies = [
        ('devtools', '0179_devtoolsmessage_shape_miss'),
    ]

    operations = [migrations.RunPython(mark, migrations.RunPython.noop)]
