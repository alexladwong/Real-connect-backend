import uuid

from django.conf import settings
from django.core.validators import MaxValueValidator, MinValueValidator
from django.db import models
from django.utils import timezone

from apps.common.models import TimeStampedModel
from apps.interests.models import Interest


class RelationshipIntention(models.TextChoices):
    SERIOUS = "serious", "Serious relationship"
    CASUAL = "casual", "Casual dating"
    FRIENDSHIP = "friendship", "Friendship"
    UNSURE = "unsure", "Not sure yet"
    NETWORKING = "networking", "Networking"


class GenderIdentity(models.TextChoices):
    WOMAN = "woman", "Woman"
    MAN = "man", "Man"
    NONBINARY = "nonbinary", "Non-binary"
    PREFER_NOT = "prefer_not", "Prefer not to say"


class ProfileVisibility(models.TextChoices):
    PUBLIC = "public", "Public"
    MATCHES_ONLY = "matches_only", "Matches only"
    PRIVATE = "private", "Private"


class PhotoModerationStatus(models.TextChoices):
    PENDING = "pending", "Pending review"
    APPROVED = "approved", "Approved"
    REJECTED = "rejected", "Rejected"


def profile_photo_upload_path(instance, filename):
    return f"profile-photos/{instance.profile.user_id}/{uuid.uuid4().hex}.{filename.split('.')[-1].lower()}"


class Profile(TimeStampedModel):
    user = models.OneToOneField(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="profile"
    )
    headline = models.CharField(max_length=120, blank=True)
    bio = models.TextField(max_length=2000, blank=True)
    gender_identity = models.CharField(
        max_length=20, choices=GenderIdentity.choices, blank=True
    )
    relationship_intentions = models.JSONField(
        default=list, blank=True,
        help_text="List of RelationshipIntention values.",
    )
    lifestyle = models.JSONField(default=dict, blank=True)
    interests = models.ManyToManyField(Interest, through="ProfileInterest", blank=True)
    languages = models.ManyToManyField("ProfileLanguage", blank=True)
    visibility = models.CharField(
        max_length=20, choices=ProfileVisibility.choices, default=ProfileVisibility.PUBLIC
    )
    is_discoverable = models.BooleanField(default=True)
    is_incognito = models.BooleanField(default=False)
    completion_percent = models.PositiveSmallIntegerField(default=0)
    # Coarse public location (never precise GPS)
    city = models.CharField(max_length=120, blank=True)
    region = models.CharField(max_length=120, blank=True)
    country_code = models.CharField(max_length=2, blank=True)
    country = models.CharField(max_length=120, blank=True)
    last_active_at = models.DateTimeField(default=timezone.now, db_index=True)
    verification_level = models.CharField(max_length=20, default="none")

    class Meta:
        indexes = [
            models.Index(fields=["is_discoverable", "visibility", "last_active_at"]),
        ]

    @property
    def age(self) -> int | None:
        if not self.user.date_of_birth:
            return None
        today = timezone.now().date()
        dob = self.user.date_of_birth
        return today.year - dob.year - ((today.month, today.day) < (dob.month, dob.day))

    @property
    def primary_photo(self):
        return self.photos.filter(is_primary=True, moderation_status=PhotoModerationStatus.APPROVED).first()

    def compute_completion(self) -> int:
        """Weighted profile completeness score."""
        checks = {
            "photo": self.photos.filter(moderation_status=PhotoModerationStatus.APPROVED).exists(),
            "bio": bool(self.bio.strip()),
            "intentions": bool(self.relationship_intentions),
            "interests": self.interests.exists(),
            "languages": self.languages.exists(),
            "dob": self.user.date_of_birth is not None,
            "location": bool(self.country_code),
        }
        weights = {"photo": 25, "bio": 15, "intentions": 15, "interests": 15,
                   "languages": 10, "dob": 10, "location": 10}
        return sum(weights[k] for k, ok in checks.items() if ok)

    def refresh_completion(self) -> None:
        self.completion_percent = self.compute_completion()
        self.save(update_fields=["completion_percent", "updated_at"])


class ProfileInterest(TimeStampedModel):
    profile = models.ForeignKey(Profile, on_delete=models.CASCADE)
    interest = models.ForeignKey(Interest, on_delete=models.CASCADE)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["profile", "interest"], name="unique_profile_interest")
        ]


class ProfileLanguage(TimeStampedModel):
    code = models.CharField(max_length=10, unique=True)
    name = models.CharField(max_length=60)

    def __str__(self):
        return self.name


class ProfilePhoto(TimeStampedModel):
    profile = models.ForeignKey(Profile, on_delete=models.CASCADE, related_name="photos")
    image = models.ImageField(upload_to=profile_photo_upload_path)
    card_image = models.ImageField(upload_to=profile_photo_upload_path, blank=True)
    profile_image = models.ImageField(upload_to=profile_photo_upload_path, blank=True)
    is_primary = models.BooleanField(default=False)
    order = models.PositiveSmallIntegerField(default=0)
    moderation_status = models.CharField(
        max_length=20, choices=PhotoModerationStatus.choices,
        default=PhotoModerationStatus.PENDING, db_index=True,
    )
    moderation_reason = models.CharField(max_length=200, blank=True)

    class Meta:
        ordering = ["order", "-created_at"]
        constraints = [
            models.UniqueConstraint(
                fields=["profile"],
                condition=models.Q(is_primary=True),
                name="unique_primary_photo_per_profile",
            )
        ]
        indexes = [models.Index(fields=["profile", "moderation_status"])]


class ProfilePreference(TimeStampedModel):
    profile = models.OneToOneField(Profile, on_delete=models.CASCADE, related_name="preference")
    age_min = models.PositiveSmallIntegerField(
        default=18, validators=[MinValueValidator(18), MaxValueValidator(120)]
    )
    age_max = models.PositiveSmallIntegerField(
        default=99, validators=[MinValueValidator(18), MaxValueValidator(120)]
    )
    max_distance_km = models.PositiveIntegerField(null=True, blank=True)
    relationship_intentions = models.JSONField(default=list, blank=True)
    interests = models.ManyToManyField(Interest, blank=True)
    languages = models.ManyToManyField(ProfileLanguage, blank=True)
    verified_only = models.BooleanField(default=False)
    show_me = models.CharField(
        max_length=20,
        choices=[("everyone", "Everyone"), ("matches", "Matches only"), ("nobody", "Nobody")],
        default="everyone",
    )
    global_discovery = models.BooleanField(default=True)
    travel_mode_enabled = models.BooleanField(default=False)



class ProfileBoost(TimeStampedModel):
    """Auditable, time-bounded discovery boost for an eligible member."""

    user = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="profile_boosts"
    )
    started_at = models.DateTimeField(default=timezone.now, db_index=True)
    expires_at = models.DateTimeField(db_index=True)

    class Meta:
        ordering = ["-started_at"]
        indexes = [models.Index(fields=["user", "-started_at"], name="prof_boost_user_start_idx")]
