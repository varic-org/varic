"""Fire agent schedules at the start of every minute (a `* * * * *` crontab), not 60 seconds
after the last pass: an interval keeps whatever second the scheduler started on, so a schedule
for 20:38 ran as late as 20:38:59. Both profiles read the row (`core.scheduler.cron_due`)."""

from django.db import migrations

TASK_NAME = 'Fire agent schedules'


def to_crontab(apps, schema_editor):
    CrontabSchedule = apps.get_model('django_celery_beat', 'CrontabSchedule')
    PeriodicTask = apps.get_model('django_celery_beat', 'PeriodicTask')
    every, _ = CrontabSchedule.objects.get_or_create(
        minute='*', hour='*', day_of_week='*', day_of_month='*', month_of_year='*', timezone='UTC'
    )
    PeriodicTask.objects.filter(name=TASK_NAME).update(crontab=every, interval=None)


def to_interval(apps, schema_editor):
    IntervalSchedule = apps.get_model('django_celery_beat', 'IntervalSchedule')
    PeriodicTask = apps.get_model('django_celery_beat', 'PeriodicTask')
    every, _ = IntervalSchedule.objects.get_or_create(every=60, period='seconds')
    PeriodicTask.objects.filter(name=TASK_NAME).update(interval=every, crontab=None)


class Migration(migrations.Migration):
    dependencies = [
        ('devtools', '0187_one_active_turn_per_chat'),
        ('django_celery_beat', '0018_improve_crontab_helptext'),
    ]

    operations = [migrations.RunPython(to_crontab, reverse_code=to_interval)]
