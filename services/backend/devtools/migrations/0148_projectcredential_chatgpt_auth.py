from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [('devtools', '0147_merge_ticket_review_note')]

    operations = [
        migrations.AddField(
            model_name='projectcredential',
            name='chatgpt_auth_enc',
            field=models.BinaryField(blank=True, null=True),
        ),
    ]
