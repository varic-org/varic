"""Drop the preview feature's tables and columns.

Three standalone tables and two columns on surviving models. Every FK pointed FROM a
preview table TO Project / auth.User, and no surviving model held an FK into one, so this
is a clean drop with no cascade reaching anything that stays.

`DevToolsPreviewSession.conversation_key` was deliberately a CharField rather than an FK
(see the model's own comment), which is why DevToolsConversation is untouched here.
"""

from django.db import migrations


class Migration(migrations.Migration):
    dependencies = [('devtools', '0116_setup_runbook_and_plan')]

    operations = [
        migrations.RemoveField(model_name='project', name='preview_screens'),
        migrations.RemoveField(model_name='devtoolsticket', name='preview_seeded'),
        migrations.DeleteModel(name='DevToolsPreviewSession'),
        migrations.DeleteModel(name='DevToolsTwinExtraction'),
        migrations.DeleteModel(name='DevToolsDesignTwin'),
    ]
