from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ('devtools', '0134_box_setup_interactive'),
    ]

    operations = [
        migrations.AddField(
            model_name='boxinstalltoken',
            name='replaced_at',
            field=models.DateTimeField(blank=True, null=True),
        ),
        migrations.AddField(
            model_name='boxinstalltoken',
            name='sealed',
            field=models.BinaryField(blank=True, null=True),
        ),
    ]
