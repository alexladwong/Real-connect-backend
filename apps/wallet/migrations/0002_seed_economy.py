from django.db import migrations


def seed(apps, schema_editor):
    PointPackage = apps.get_model("wallet", "PointPackage")
    ActionCost = apps.get_model("wallet", "ActionCost")
    WalletConfig = apps.get_model("wallet", "WalletConfig")

    WalletConfig.objects.get_or_create(
        singleton_key="default", defaults={"welcome_points": 500, "low_balance_threshold": 50}
    )
    PointPackage.objects.get_or_create(
        name="Starter Pack",
        defaults={
            "description": "500 Real-Connect coins",
            "coins": 500,
            "price_ugx": 70000,
            "price_usd_cents": 1900,
            "bonus_coins": 0,
            "is_active": True,
            "sort_order": 1,
        },
    )
    ActionCost.objects.get_or_create(
        key="profile_boost",
        defaults={
            "label": "Profile boost",
            "cost_points": 50,
            "is_active": True,
            "description": "Boost your profile in discovery for 24 hours",
        },
    )


def unseed(apps, schema_editor):
    pass


class Migration(migrations.Migration):
    dependencies = [("wallet", "0001_initial")]
    operations = [migrations.RunPython(seed, unseed)]
