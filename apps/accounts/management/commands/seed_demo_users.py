"""Seed five demo members with complete, verified profiles for development."""
import io
import os
from datetime import date

from django.contrib.gis.geos import Point
from django.conf import settings
from django.core.files.base import ContentFile
from django.core.management.base import BaseCommand, CommandError
from django.utils import timezone
from PIL import Image, ImageDraw

from apps.accounts.models import AccountStatus, User
from apps.interests.models import Interest
from apps.location.models import LocationSource, UserLocation
from apps.profiles.models import (
    GenderIdentity,
    PhotoModerationStatus,
    Profile,
    ProfileLanguage,
)

PEOPLE = [
    {
        "email": "demo.amara@realconnect.dev",
        "display_name": "Amara Okafor",
        "dob": date(1993, 4, 12),
        "headline": "Architect by day, salsa dancer by night",
        "bio": "Lagos-born, Lisbon-based. I restore old buildings and believe the best conversations happen over terrible coffee.",
        "gender": GenderIdentity.WOMAN,
        "intentions": ["serious", "friendship"],
        "city": "Lisbon", "region": "Lisboa", "country_code": "PT", "country": "Portugal",
        "point": (-9.1393, 38.7223),
        "interests": [("Architecture", "architecture", "arts"), ("Salsa", "salsa", "sports"), ("Coffee", "coffee", "food")],
        "languages": [("en", "English"), ("pt", "Portuguese")],
        "color": (155, 89, 106),
        "portrait": "https://randomuser.me/api/portraits/women/44.jpg",
    },
    {
        "email": "demo.jonas@realconnect.dev",
        "display_name": "Jonas Weber",
        "dob": date(1990, 9, 30),
        "headline": "Software engineer who climbs on weekends",
        "bio": "Berlin nerd with a soft spot for vinyl and long train rides. Looking for someone to split a apartment-hunt saga with.",
        "gender": GenderIdentity.MAN,
        "intentions": ["serious", "casual"],
        "city": "Berlin", "region": "Berlin", "country_code": "DE", "country": "Germany",
        "point": (13.4050, 52.5200),
        "interests": [("Climbing", "climbing", "sports"), ("Vinyl records", "vinyl", "arts"), ("Hiking", "hiking", "sports")],
        "languages": [("de", "German"), ("en", "English")],
        "color": (23, 27, 38),
        "portrait": "https://randomuser.me/api/portraits/men/32.jpg",
    },
    {
        "email": "demo.priya@realconnect.dev",
        "display_name": "Priya Sharma",
        "dob": date(1995, 1, 18),
        "headline": "ER doctor, amateur baker, chronic overthinker",
        "bio": "Mumbai -> Toronto. I save lives by day and burn my kitchen experiments by night. Swipe right if you like loud laughter.",
        "gender": GenderIdentity.WOMAN,
        "intentions": ["serious"],
        "city": "Toronto", "region": "Ontario", "country_code": "CA", "country": "Canada",
        "point": (-79.3832, 43.6532),
        "interests": [("Baking", "baking", "food"), ("Medicine", "medicine", "values"), ("Bollywood", "bollywood", "arts")],
        "languages": [("en", "English"), ("hi", "Hindi")],
        "color": (198, 166, 107),
        "portrait": "https://randomuser.me/api/portraits/women/65.jpg",
    },
    {
        "email": "demo.mateo@realconnect.dev",
        "display_name": "Mateo Alvarez",
        "dob": date(1992, 7, 5),
        "headline": "Photographer chasing golden hour",
        "bio": "Mexico City native now in Buenos Aires. I shoot street portraits and make the best medialunas on this side of the Andes.",
        "gender": GenderIdentity.MAN,
        "intentions": ["casual", "friendship", "networking"],
        "city": "Buenos Aires", "region": "CABA", "country_code": "AR", "country": "Argentina",
        "point": (-58.3816, -34.6037),
        "interests": [("Photography", "photography", "arts"), ("Street food", "street-food", "food"), ("Football", "football", "sports")],
        "languages": [("es", "Spanish"), ("en", "English")],
        "color": (107, 114, 128),
        "portrait": "https://randomuser.me/api/portraits/men/85.jpg",
    },
    {
        "email": "demo.lin@realconnect.dev",
        "display_name": "Lin Chen",
        "dob": date(1996, 11, 22),
        "headline": "Product designer & tea sommelier in training",
        "bio": "Taipei -> Singapore. I design apps by day and hunt for the perfect oolong by night. Looking for a fellow curious human.",
        "gender": GenderIdentity.WOMAN,
        "intentions": ["serious", "friendship"],
        "city": "Singapore", "region": "Singapore", "country_code": "SG", "country": "Singapore",
        "point": (103.8198, 1.3521),
        "interests": [("Tea", "tea", "food"), ("UX design", "ux-design", "technology"), ("Museums", "museums", "arts")],
        "languages": [("en", "English"), ("zh", "Mandarin")],
        "color": (90, 110, 140),
        "portrait": "https://randomuser.me/api/portraits/women/12.jpg",
    },
]


def fetch_portrait(url: str | None) -> bytes | None:
    """Download a portrait image; returns None on any failure."""
    if not url:
        return None
    import urllib.request

    try:
        req = urllib.request.Request(url, headers={"User-Agent": "RealConnect/1.0"})
        with urllib.request.urlopen(req, timeout=10) as resp:
            data = resp.read(2 * 1024 * 1024)
        return data if data[:3] == b"\xff\xd8\xff" else None  # JPEG magic bytes
    except Exception:
        return None


def avatar_png(name: str, color: tuple[int, int, int]) -> bytes:
    """Simple branded avatar: solid colour + initials."""
    img = Image.new("RGB", (600, 600), color)
    draw = ImageDraw.Draw(img)
    initials = "".join(part[0] for part in name.split()[:2]).upper()
    # Approximate centred text using default font at large size.
    try:
        from PIL import ImageFont

        font = ImageFont.truetype("/System/Library/Fonts/Helvetica.ttc", 220)
    except Exception:
        font = ImageFont.load_default()
    bbox = draw.textbbox((0, 0), initials, font=font)
    w, h = bbox[2] - bbox[0], bbox[3] - bbox[1]
    draw.text(((600 - w) / 2 - bbox[0], (600 - h) / 2 - bbox[1]), initials, fill=(244, 238, 230), font=font)
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()


class Command(BaseCommand):
    help = "Create five demo users with verified profiles, photos and locations."

    def add_arguments(self, parser):
        parser.add_argument(
            "--refresh-photos",
            action="store_true",
            help="Replace existing demo photos with the configured portraits.",
        )

    def handle(self, *args, **options):
        if not settings.DEBUG:
            raise CommandError("seed_demo_users is disabled when DEBUG=False.")

        demo_password = os.environ.get("DEMO_USER_PASSWORD", "")
        existing_emails = set(
            User.objects.filter(email__in=[person["email"] for person in PEOPLE])
            .values_list("email", flat=True)
        )
        if len(existing_emails) < len(PEOPLE) and not demo_password:
            raise CommandError(
                "Set DEMO_USER_PASSWORD locally before creating demo accounts."
            )
        if demo_password and len(demo_password) < 12:
            raise CommandError("DEMO_USER_PASSWORD must be at least 12 characters.")

        for person in PEOPLE:
            user, created = User.objects.get_or_create(
                email=person["email"],
                defaults={
                    "status": AccountStatus.ACTIVE,
                    "display_name": person["display_name"],
                    "date_of_birth": person["dob"],
                    "is_adult_confirmed": True,
                    "email_verified_at": timezone.now(),
                },
            )
            if not created:
                user.status = AccountStatus.ACTIVE
                user.email_verified_at = user.email_verified_at or timezone.now()
                user.save(update_fields=["status", "email_verified_at", "updated_at"])
            if created:
                user.set_password(demo_password)
                user.save(update_fields=["password", "updated_at"])

            profile, _ = Profile.objects.get_or_create(user=user)
            profile.headline = person["headline"]
            profile.bio = person["bio"]
            profile.gender_identity = person["gender"]
            profile.relationship_intentions = person["intentions"]
            profile.city = person["city"]
            profile.region = person["region"]
            profile.country_code = person["country_code"]
            profile.country = person["country"]
            profile.verification_level = "email"
            profile.is_discoverable = True
            profile.save()

            interests = []
            for name, slug, category in person["interests"]:
                interests.append(
                    Interest.objects.get_or_create(
                        slug=slug,
                        defaults={"name": name, "category": category},
                    )[0]
                )
            profile.interests.set(interests)

            languages = []
            for code, name in person["languages"]:
                languages.append(
                    ProfileLanguage.objects.get_or_create(code=code, defaults={"name": name})[0]
                )
            profile.languages.set(languages)

            if options["refresh_photos"]:
                for old_photo in profile.photos.all():
                    old_photo.image.delete(save=False)
                    old_photo.card_image.delete(save=False)
                    old_photo.profile_image.delete(save=False)
                    old_photo.delete()

            if not profile.photos.exists():
                from django.core.files.uploadedfile import SimpleUploadedFile
                from apps.profiles.services import create_photo_renditions, validate_and_clean_photo

                photo_bytes, filename = fetch_portrait(person.get("portrait")), "avatar.png"
                if photo_bytes is None:
                    photo_bytes = avatar_png(person["display_name"], person["color"])
                else:
                    filename = "avatar.jpg"
                upload_type = "image/jpeg" if filename.endswith(".jpg") else "image/png"
                clean_bytes, ext = validate_and_clean_photo(
                    SimpleUploadedFile(filename, photo_bytes, content_type=upload_type)
                )
                card_bytes, profile_bytes = create_photo_renditions(clean_bytes)
                photo = profile.photos.create(
                    image=ContentFile(clean_bytes, name=f"avatar.{ext}"),
                    is_primary=True,
                    moderation_status=PhotoModerationStatus.APPROVED,
                )
                photo.card_image.save("card.webp", ContentFile(card_bytes), save=False)
                photo.profile_image.save("profile.webp", ContentFile(profile_bytes), save=False)
                photo.save(update_fields=["card_image", "profile_image"])

            lon, lat = person["point"]
            UserLocation.objects.update_or_create(
                user=user,
                defaults={
                    "point": Point(lon, lat, srid=4326),
                    "source": LocationSource.MANUAL,
                    "city": person["city"],
                    "region": person["region"],
                    "country_code": person["country_code"],
                    "country": person["country"],
                    "detected_at": timezone.now(),
                },
            )

            profile.refresh_completion()
            self.stdout.write(self.style.SUCCESS(f"Seeded {person['display_name']} <{person['email']}>"))

