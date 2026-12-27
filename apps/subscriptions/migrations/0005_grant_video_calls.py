from django.db import migrations, models


def grant_video_calls(apps, schema_editor):
    MembershipPlan = apps.get_model("subscriptions", "MembershipPlan")
    PlanEntitlement = apps.get_model("subscriptions", "PlanEntitlement")
    for tier in ("premium", "elite"):
        plan = MembershipPlan.objects.filter(tier=tier, is_active=True).first()
        if plan:
            PlanEntitlement.objects.get_or_create(
                plan=plan,
                key="video_calls",
                defaults={"value": {}},
            )


class Migration(migrations.Migration):
    dependencies = [
        ("subscriptions", "0004_grant_audio_calls"),
    ]

    operations = [
        migrations.AlterField(
            model_name="planentitlement",
            name="key",
            field=models.CharField(
                choices=[
                    ("advanced_discovery", "Advanced discovery filters"),
                    ("extra_likes", "Additional daily likes"),
                    ("compatibility_insights", "Compatibility insights"),
                    ("travel_discovery", "Travel mode discovery"),
                    ("profile_boost", "Profile boost"),
                    ("read_receipts", "Read receipts"),
                    ("incognito", "Incognito browsing"),
                    ("priority_support", "Priority support"),
                    ("audio_calls", "Audio calling"),
                    ("video_calls", "Video calling"),
                ],
                max_length=40,
            ),
        ),
        migrations.RunPython(grant_video_calls, migrations.RunPython.noop),
    ]
