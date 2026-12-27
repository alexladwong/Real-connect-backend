from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("calls", "0001_initial")]

    operations = [
        migrations.AddField(
            model_name="callsession",
            name="call_type",
            field=models.CharField(
                choices=[("audio", "Audio"), ("video", "Video")],
                default="audio",
                max_length=10,
            ),
        ),
    ]
