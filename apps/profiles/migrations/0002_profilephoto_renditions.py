# Generated for profile photo rendition storage.
from django.db import migrations, models

import apps.profiles.models


class Migration(migrations.Migration):
    dependencies = [
        ("profiles", "0001_initial"),
    ]

    operations = [
        migrations.AddField(
            model_name="profilephoto",
            name="card_image",
            field=models.ImageField(blank=True, upload_to=apps.profiles.models.profile_photo_upload_path),
        ),
        migrations.AddField(
            model_name="profilephoto",
            name="profile_image",
            field=models.ImageField(blank=True, upload_to=""),
        ),
    ]
