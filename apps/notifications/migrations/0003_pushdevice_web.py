from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("notifications", "0002_pushdevice"),
    ]

    operations = [
        migrations.AlterField(
            model_name="pushdevice",
            name="token",
            field=models.CharField(max_length=2048),
        ),
        migrations.AlterField(
            model_name="pushdevice",
            name="platform",
            field=models.CharField(
                choices=[("android", "Android"), ("ios", "iOS"), ("web", "Web")],
                max_length=10,
            ),
        ),
    ]
