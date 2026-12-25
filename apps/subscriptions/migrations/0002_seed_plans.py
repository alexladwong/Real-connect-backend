from django.db import migrations


def seed(apps, schema_editor):
    from apps.subscriptions.services import seed_default_plans
    seed_default_plans()


def unseed(apps, schema_editor):
    MembershipPlan = apps.get_model("subscriptions", "MembershipPlan")
    MembershipPlan.objects.exclude(tier="free").delete()


class Migration(migrations.Migration):
    dependencies = [("subscriptions", "0001_initial")]
    operations = [migrations.RunPython(seed, unseed)]
