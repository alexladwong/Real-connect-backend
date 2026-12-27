from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("calls", "0002_callsession_call_type")]

    operations = [
        migrations.AddField(
            model_name="callsession",
            name="billed_minutes",
            field=models.PositiveIntegerField(
                default=0,
                help_text="Free-member audio minutes already charged.",
            ),
        ),
    ]
