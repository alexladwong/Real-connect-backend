from django.db import migrations


def configure_elite_profile_boost(apps, schema_editor):
    MembershipPlan = apps.get_model("subscriptions", "MembershipPlan")
    PlanEntitlement = apps.get_model("subscriptions", "PlanEntitlement")
    elite = MembershipPlan.objects.filter(tier="elite").first()
    if elite:
        PlanEntitlement.objects.update_or_create(
            plan=elite, key="profile_boost",
            defaults={"value": {"duration_minutes": 30, "cooldown_hours": 24}},
        )


class Migration(migrations.Migration):
    dependencies = [("subscriptions", "0005_grant_video_calls")]
    operations = [
        migrations.RunPython(configure_elite_profile_boost, migrations.RunPython.noop),
    ]