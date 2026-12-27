"""Seed a useful starter interest catalogue for new member onboarding."""
from django.db import migrations

INTERESTS = [
            ("Adventure travel", "adventure-travel", "travel"),
            ("Backpacking", "backpacking", "travel"),
            ("Beach holidays", "beach-holidays", "travel"),
            ("City breaks", "city-breaks", "travel"),
            ("Camping", "camping", "travel"),
            ("Cultural travel", "cultural-travel", "travel"),
            ("Hiking", "hiking", "travel"),
            ("Road trips", "road-trips", "travel"),
            ("Wildlife", "wildlife", "travel"),
            ("Cooking", "cooking", "food"),
            ("Coffee", "coffee", "food"),
            ("Fine dining", "fine-dining", "food"),
            ("Healthy eating", "healthy-eating", "food"),
            ("Street food", "street-food", "food"),
            ("Wine culture", "wine-culture", "food"),
            ("Basketball", "basketball", "sports"),
            ("Cycling", "cycling", "sports"),
            ("Dance fitness", "dance-fitness", "sports"),
            ("Football", "football", "sports"),
            ("Gym", "gym", "sports"),
            ("Running", "running", "sports"),
            ("Swimming", "swimming", "sports"),
            ("Tennis", "tennis", "sports"),
            ("Yoga", "yoga", "sports"),
            ("Books", "books", "hobby"),
            ("Board games", "board-games", "hobby"),
            ("Gardening", "gardening", "hobby"),
            ("Gaming", "gaming", "hobby"),
            ("Photography", "photography", "hobby"),
            ("Podcasts", "podcasts", "hobby"),
            ("Volunteering", "volunteering", "hobby"),
            ("Writing", "writing", "hobby"),
            ("Art galleries", "art-galleries", "arts"),
            ("Concerts", "concerts", "arts"),
            ("Film", "film", "arts"),
            ("Live music", "live-music", "arts"),
            ("Museums", "museums", "arts"),
            ("Theatre", "theatre", "arts"),
            ("Artificial intelligence", "artificial-intelligence", "technology"),
            ("Coding", "coding", "technology"),
            ("Cybersecurity", "cybersecurity", "technology"),
            ("Entrepreneurship", "entrepreneurship", "technology"),
            ("Startups", "startups", "technology"),
            ("Business", "business", "lifestyle"),
            ("Career growth", "career-growth", "lifestyle"),
            ("Fashion", "fashion", "lifestyle"),
            ("Fitness", "fitness", "lifestyle"),
            ("Personal development", "personal-development", "lifestyle"),
            ("Spiritual growth", "spiritual-growth", "values"),
            ("Family", "family", "values"),
            ("Honesty", "honesty", "values"),
            ("Kindness", "kindness", "values"),
            ("Faith", "faith", "values"),
            ("Community service", "community-service", "values"),
]


def seed_interests(apps, schema_editor):
    Interest = apps.get_model("interests", "Interest")
    for name, slug, category in INTERESTS:
        Interest.objects.get_or_create(
            slug=slug,
            defaults={"name": name, "category": category, "is_active": True},
        )


def unseed_interests(apps, schema_editor):
    Interest = apps.get_model("interests", "Interest")
    Interest.objects.filter(slug__in=[row[1] for row in INTERESTS]).delete()


class Migration(migrations.Migration):
    dependencies = [("interests", "0001_initial")]
    operations = [migrations.RunPython(seed_interests, unseed_interests)]