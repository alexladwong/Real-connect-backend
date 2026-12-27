from django.db import migrations, models


def seed_usage_costs(apps, schema_editor):
    WalletConfig = apps.get_model("wallet", "WalletConfig")
    ActionCost = apps.get_model("wallet", "ActionCost")

    WalletConfig.objects.update_or_create(
        singleton_key="default",
        defaults={"welcome_points": 500, "call_min_coins": 10},
    )
    ActionCost.objects.update_or_create(
        key="message_send",
        defaults={
            "label": "Send a message",
            "cost_points": 1,
            "is_active": True,
            "description": "One point per message for free members",
        },
    )
    ActionCost.objects.update_or_create(
        key="audio_call_minute",
        defaults={
            "label": "Audio call minute",
            "cost_points": 10,
            "is_active": True,
            "description": "Ten points per started minute for free members",
        },
    )


class Migration(migrations.Migration):
    dependencies = [("wallet", "0005_profile_reward")]

    operations = [
        migrations.AlterField(
            model_name="walletconfig",
            name="welcome_points",
            field=models.PositiveIntegerField(
                default=500,
                help_text="Welcome coins granted once when a member registers.",
            ),
        ),
        migrations.AlterField(
            model_name="walletconfig",
            name="call_min_coins",
            field=models.PositiveIntegerField(
                default=10,
                help_text="Minimum wallet balance required to start a free audio call.",
            ),
        ),
        migrations.RunPython(seed_usage_costs, migrations.RunPython.noop),
    ]
