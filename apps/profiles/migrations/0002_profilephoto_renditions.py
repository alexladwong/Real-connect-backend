# Generated for profile photo rendition storage.
from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("profiles", "0001_initial"),
    ]

    operations = [
        migrations.AddField(
            model_name="profilephoto",
            name="card_image",
            field=models.ImageField(blank=True, upload_to=""),
        ),
        migrations.AddField(
            model_name="profilephoto",
            name="profile_image",
            field=models.ImageField(blank=True, upload_to=""),
        ),
    ]
