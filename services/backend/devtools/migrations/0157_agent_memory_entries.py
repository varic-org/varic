import re

from django.db import migrations

SPLIT = re.compile(r'^[ \t]*§[ \t]*$', re.M)


def forwards(apps, schema_editor):
    Agent = apps.get_model('devtools', 'Agent')
    for agent in Agent.objects.exclude(memory={}):
        files = dict(agent.memory or {})
        for name in ('MEMORY.md', 'PEOPLE.md'):
            text = files.get(name) or ''
            if text.strip() and not SPLIT.search(text):
                files[name] = '\n§\n'.join(x.strip() for x in text.splitlines() if x.strip())
        if files != agent.memory:
            Agent.objects.filter(pk=agent.pk).update(memory=files)


class Migration(migrations.Migration):
    dependencies = [('devtools', '0156_hostwork_check')]
    operations = [migrations.RunPython(forwards, migrations.RunPython.noop)]
