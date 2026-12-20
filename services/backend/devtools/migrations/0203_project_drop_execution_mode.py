from django.db import migrations


class Migration(migrations.Migration):
    dependencies = [('devtools', '0202_models_2026_12')]

    operations = [migrations.RemoveField(model_name='project', name='execution_mode')]
