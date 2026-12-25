from django.db import migrations


def grant_audio_calls(apps, schema_editor):
    PlanEntitlement = apps.get_model("subscriptions", "PlanEntitlement")
    MembershipPlan = apps.get_model("subscriptions", "MembershipPlan")
    for tier in ("premium", "elite"):
        plan = MembershipPlan.objects.filter(tier=tier).first()
        if plan:
            PlanEntitlement.objects.get_or_create(plan=plan, key="audio_calls", defaults={"value": {}})


class Migration(migrations.Migration):
    dependencies = [("subscriptions", "0003_alter_planentitlement_key")]
    operations = [migrations.RunPython(grant_audio_calls, migrations.RunPython.noop)]
