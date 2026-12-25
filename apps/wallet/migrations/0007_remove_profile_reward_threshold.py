from django.db import migrations


class Migration(migrations.Migration):
    dependencies = [("wallet", "0006_registration_and_usage_costs")]

    operations = [
        migrations.RemoveField(
            model_name="walletconfig",
            name="profile_reward_min_completion",
        ),
    ]
