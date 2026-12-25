from django.db import migrations, models


def set_reward_50(apps, schema_editor):
    WalletConfig = apps.get_model("wallet", "WalletConfig")
    WalletConfig.objects.filter(singleton_key="default").update(welcome_points=50)


class Migration(migrations.Migration):
    dependencies = [("wallet", "0004_walletconfig_call_min_coins")]

    operations = [
        migrations.AlterField(
            model_name="walletconfig",
            name="welcome_points",
            field=models.PositiveIntegerField(
                default=50,
                help_text="Coins granted once a member's profile reaches the completion threshold.",
            ),
        ),
        migrations.AddField(
            model_name="walletconfig",
            name="profile_reward_min_completion",
            field=models.PositiveIntegerField(
                default=80,
                help_text="Profile completion percent required to earn the coin reward.",
            ),
        ),
        migrations.RunPython(set_reward_50, migrations.RunPython.noop),
    ]
