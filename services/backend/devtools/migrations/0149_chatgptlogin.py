import uuid

import django.db.models.deletion
from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [('devtools', '0148_projectcredential_chatgpt_auth')]

    operations = [
        migrations.CreateModel(
            name='ChatGptLogin',
            fields=[
                (
                    'id',
                    models.UUIDField(
                        default=uuid.uuid4, editable=False, primary_key=True, serialize=False
                    ),
                ),
                (
                    'state',
                    models.CharField(
                        choices=[('pending', 'Pending'), ('done', 'Done'), ('failed', 'Failed')],
                        default='pending',
                        max_length=10,
                    ),
                ),
                ('account', models.CharField(blank=True, default='', max_length=200)),
                ('created_at', models.DateTimeField(auto_now_add=True)),
                (
                    'project',
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.CASCADE,
                        related_name='+',
                        to='devtools.project',
                    ),
                ),
            ],
        ),
    ]
