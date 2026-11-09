import django.db.models.deletion
from django.conf import settings
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('devtools', '0029_ticket_cost_observability'),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.CreateModel(
            name='RunSession',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('created_at', models.DateTimeField(auto_now_add=True)),
                ('updated_at', models.DateTimeField(auto_now=True)),
                ('base_branch', models.CharField(blank=True, default='', max_length=200)),
                ('status', models.CharField(
                    choices=[('active', 'Active'), ('closed', 'Closed')],
                    default='active',
                    max_length=20,
                )),
                ('closed_at', models.DateTimeField(blank=True, null=True)),
                ('owner', models.ForeignKey(
                    on_delete=django.db.models.deletion.CASCADE,
                    related_name='run_sessions',
                    to=settings.AUTH_USER_MODEL,
                )),
                ('project', models.ForeignKey(
                    on_delete=django.db.models.deletion.CASCADE,
                    related_name='run_sessions',
                    to='devtools.project',
                )),
            ],
            options={
                'verbose_name_plural': 'run sessions',
                'ordering': ['-created_at'],
            },
        ),
        migrations.AddField(
            model_name='run',
            name='session',
            field=models.ForeignKey(
                blank=True,
                null=True,
                on_delete=django.db.models.deletion.SET_NULL,
                related_name='runs',
                to='devtools.runsession',
            ),
        ),
    ]
