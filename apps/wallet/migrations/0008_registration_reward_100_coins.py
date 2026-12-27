from django.db import migrations, models


def reduce_existing_welcome_reward(apps, schema_editor):
    WalletConfig = apps.get_model("wallet", "WalletConfig")
    WalletConfig.objects.filter(singleton_key="default", welcome_points=500).update(welcome_points=100)


class Migration(migrations.Migration):
    dependencies = [("wallet", "0007_remove_profile_reward_threshold")]

    operations = [
        migrations.AlterField(
            model_name="walletconfig",
            name="welcome_points",
            field=models.PositiveIntegerField(
                default=100,
                help_text="Welcome coins granted once when a member registers.",
            ),
        ),
        migrations.RunPython(reduce_existing_welcome_reward, migrations.RunPython.noop),
    ]