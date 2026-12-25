"""Generate missing card/profile WebP renditions for stored profile photos."""
from django.core.files.base import ContentFile
from django.core.management.base import BaseCommand
from django.db.models import Q

from apps.profiles.models import ProfilePhoto
from apps.profiles.services import create_photo_renditions


class Command(BaseCommand):
    help = "Backfill 640px card and 1600px profile renditions for existing photos."

    def handle(self, *args, **options):
        processed = 0
        failed = 0
        queryset = ProfilePhoto.objects.filter(Q(card_image="") | Q(profile_image=""))
        for photo in queryset.iterator():
            try:
                photo.image.open("rb")
                try:
                    source = photo.image.read()
                finally:
                    photo.image.close()
                card_bytes, profile_bytes = create_photo_renditions(source)
                if not photo.card_image:
                    photo.card_image.save("card.webp", ContentFile(card_bytes), save=False)
                if not photo.profile_image:
                    photo.profile_image.save("profile.webp", ContentFile(profile_bytes), save=False)
                photo.save(update_fields=["card_image", "profile_image", "updated_at"])
                processed += 1
            except Exception as exc:
                failed += 1
                self.stderr.write(f"Photo {photo.pk}: {exc}")
        self.stdout.write(self.style.SUCCESS(f"Processed {processed} photos; failed {failed}."))
