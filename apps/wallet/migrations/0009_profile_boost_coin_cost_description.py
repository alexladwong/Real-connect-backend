from django.db import migrations


def describe_profile_boost_cost(apps, schema_editor):
    ActionCost = apps.get_model("wallet", "ActionCost")
    ActionCost.objects.filter(key="profile_boost", cost_points=50).update(
        label="Profile boost",
        description="50 coins per 30-minute Elite profile boost; one activation every 24 hours.",
        is_active=True,
    )


class Migration(migrations.Migration):
    dependencies = [("wallet", "0008_registration_reward_100_coins")]

    operations = [
        migrations.RunPython(describe_profile_boost_cost, migrations.RunPython.noop),
    ]
