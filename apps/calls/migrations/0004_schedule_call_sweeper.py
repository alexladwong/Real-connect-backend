"""Schedule the periodic stale-call sweeper via django-celery-beat."""
from django.db import migrations


def create_periodic_task(apps, schema_editor):
    IntervalSchedule = apps.get_model("django_celery_beat", "IntervalSchedule")
    PeriodicTask = apps.get_model("django_celery_beat", "PeriodicTask")

    interval, _ = IntervalSchedule.objects.get_or_create(
        every=1, period="minutes",
    )
    PeriodicTask.objects.get_or_create(
        name="calls-sweep-stale-calls",
        defaults={
            "task": "apps.calls.tasks.sweep_stale_calls",
            "interval": interval,
            "enabled": True,
        },
    )


def remove_periodic_task(apps, schema_editor):
    PeriodicTask = apps.get_model("django_celery_beat", "PeriodicTask")
    PeriodicTask.objects.filter(name="calls-sweep-stale-calls").delete()


class Migration(migrations.Migration):

    dependencies = [
        ("calls", "0003_callsession_billed_minutes"),
        ("django_celery_beat", "0019_alter_periodictasks_options"),
    ]

    operations = [
        migrations.RunPython(create_periodic_task, remove_periodic_task),
    ]
