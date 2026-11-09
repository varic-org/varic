from django.db import migrations, models


class Migration(migrations.Migration):

    initial = True

    dependencies = [
    ]

    operations = [
        migrations.CreateModel(
            name='DevToolsTicket',
            fields=[
                ('created_at', models.DateTimeField(auto_now_add=True)),
                ('updated_at', models.DateTimeField(auto_now=True)),
                ('id', models.CharField(max_length=20, primary_key=True, serialize=False)),
                ('vertical', models.CharField(max_length=50)),
                ('agent', models.CharField(max_length=50)),
                ('type', models.CharField(max_length=20)),
                ('status', models.CharField(default='ready', max_length=20)),
                ('started_at', models.DateTimeField(blank=True, null=True)),
                ('prerequisites', models.JSONField(default=list)),
                ('what_to_do', models.TextField()),
                ('acceptance_criteria', models.JSONField(default=list)),
                ('notes', models.TextField(blank=True)),
            ],
            options={
                'verbose_name_plural': 'tickets',
                'ordering': ['id'],
                'abstract': False,
            },
        ),
        migrations.CreateModel(
            name='DevToolsAgent',
            fields=[
                ('created_at', models.DateTimeField(auto_now_add=True)),
                ('updated_at', models.DateTimeField(auto_now=True)),
                ('id', models.CharField(max_length=50, primary_key=True, serialize=False)),
                ('description', models.CharField(blank=True, max_length=200)),
                ('body', models.TextField()),
            ],
            options={
                'verbose_name_plural': 'agents',
                'ordering': ['id'],
                'abstract': False,
            },
        ),
    ]
