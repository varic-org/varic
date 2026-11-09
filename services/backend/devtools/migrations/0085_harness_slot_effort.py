# FB-19: per-slot reasoning effort on a harness. NULL = unset (the model runs
# on its own default). Values are validated at the API against the catalog
# row's reasoning_levels, so a model with no runtime effort knob never stores
# one.
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('devtools', '0084_drop_tier_harnesses'),
    ]

    operations = [
        migrations.AddField(
            model_name='devtoolsharness',
            name='worker_effort',
            field=models.CharField(max_length=16, null=True, blank=True),
        ),
        migrations.AddField(
            model_name='devtoolsharness',
            name='review_effort',
            field=models.CharField(max_length=16, null=True, blank=True),
        ),
    ]
