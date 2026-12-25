"""
Account management: users, sessions, verification tokens, MFA, passkeys,
login events and consent records.
"""
import uuid

from django.contrib.auth.models import AbstractBaseUser, BaseUserManager, PermissionsMixin
from django.db import models
from django.utils import timezone

from apps.common.models import TimeStampedModel


class AccountStatus(models.TextChoices):
    PENDING_VERIFICATION = "pending_verification", "Pending verification"
    ACTIVE = "active", "Active"
    SUSPENDED = "suspended", "Suspended"
    RESTRICTED = "restricted", "Restricted"
    DEACTIVATED = "deactivated", "Deactivated"
    DELETION_PENDING = "deletion_pending", "Deletion pending"
    DELETED = "deleted", "Deleted"


class UserManager(BaseUserManager):
    def create_user(self, email: str, password: str | None = None, **extra):
        if not email:
            raise ValueError("Email is required")
        email = self.normalize_email(email).lower()
        user = self.model(email=email, **extra)
        user.set_password(password)
        user.save(using=self._db)
        return user

    def create_superuser(self, email: str, password: str | None = None, **extra):
        extra.setdefault("is_staff_user", True)
        extra.setdefault("is_superuser", True)
        extra.setdefault("status", AccountStatus.ACTIVE)
        return self.create_user(email, password, **extra)


class User(AbstractBaseUser, PermissionsMixin, TimeStampedModel):
    """Custom user: UUID pk, email as login identifier."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    email = models.EmailField(unique=True, db_index=True)
    status = models.CharField(
        max_length=32, choices=AccountStatus.choices, default=AccountStatus.PENDING_VERIFICATION, db_index=True
    )
    display_name = models.CharField(max_length=80, blank=True)
    date_of_birth = models.DateField(null=True, blank=True)
    is_adult_confirmed = models.BooleanField(default=False)
    email_verified_at = models.DateTimeField(null=True, blank=True)
    phone = models.CharField(max_length=32, blank=True)
    phone_verified_at = models.DateTimeField(null=True, blank=True)
    mfa_enabled = models.BooleanField(default=False)
    is_staff_user = models.BooleanField(default=False, help_text="Can access admin API (subject to roles).")
    # Subject of the linked Neon Auth (Managed Better Auth) identity. Linking is
    # explicit from an authenticated Django session so a sign-up with an
    # unverified Neon Auth email can never take over an existing account.
    neon_auth_user_id = models.CharField(max_length=64, unique=True, null=True, blank=True)
    last_login_ip_hash = models.CharField(max_length=64, blank=True)
    deleted_at = models.DateTimeField(null=True, blank=True)

    USERNAME_FIELD = "email"
    REQUIRED_FIELDS: list[str] = []

    objects = UserManager()

    class Meta:
        indexes = [models.Index(fields=["status", "created_at"])]

    def __str__(self) -> str:
        return self.email

    @property
    def is_active(self) -> bool:
        return self.status in (
            AccountStatus.ACTIVE,
            AccountStatus.RESTRICTED,
        ) and self.deleted_at is None

    @property
    def is_staff(self) -> bool:
        return self.is_staff_user

    @property
    def can_authenticate(self) -> bool:
        return self.status not in (
            AccountStatus.SUSPENDED,
            AccountStatus.DEACTIVATED,
            AccountStatus.DELETION_PENDING,
            AccountStatus.DELETED,
        ) and self.deleted_at is None

    def get_full_name(self) -> str:
        return self.display_name or self.email


class UserSession(TimeStampedModel):
    """Server-side session record enabling revocation."""

    user = models.ForeignKey(User, on_delete=models.CASCADE, related_name="sessions")
    session_key = models.CharField(max_length=64, unique=True, db_index=True)
    device_label = models.CharField(max_length=120, blank=True)
    ip_hash = models.CharField(max_length=64, blank=True)
    user_agent = models.CharField(max_length=300, blank=True)
    is_active = models.BooleanField(default=True)
    last_seen_at = models.DateTimeField(default=timezone.now)
    revoked_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        indexes = [models.Index(fields=["user", "is_active"])]

    def revoke(self) -> None:
        self.is_active = False
        self.revoked_at = timezone.now()
        self.save(update_fields=["is_active", "revoked_at"])


class EmailVerification(TimeStampedModel):
    user = models.ForeignKey(User, on_delete=models.CASCADE, related_name="email_verifications")
    token_hash = models.CharField(max_length=64, unique=True, db_index=True)
    expires_at = models.DateTimeField()
    consumed_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        indexes = [models.Index(fields=["user", "created_at"])]


class PasswordReset(TimeStampedModel):
    user = models.ForeignKey(User, on_delete=models.CASCADE, related_name="password_resets")
    token_hash = models.CharField(max_length=64, unique=True, db_index=True)
    expires_at = models.DateTimeField()
    consumed_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        indexes = [models.Index(fields=["user", "created_at"])]


class MFADevice(TimeStampedModel):
    user = models.ForeignKey(User, on_delete=models.CASCADE, related_name="mfa_devices")
    name = models.CharField(max_length=80, default="Authenticator")
    secret = models.CharField(max_length=64)
    is_active = models.BooleanField(default=True)
    last_used_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["user", "name"], name="unique_mfa_device_name")]


class PasskeyCredential(TimeStampedModel):
    user = models.ForeignKey(User, on_delete=models.CASCADE, related_name="passkeys")
    credential_id = models.CharField(max_length=512, unique=True, db_index=True)
    public_key = models.TextField()
    sign_count = models.PositiveIntegerField(default=0)
    transports = models.JSONField(default=list, blank=True)
    name = models.CharField(max_length=80, blank=True)
    last_used_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        indexes = [models.Index(fields=["user", "created_at"])]


class LoginEvent(TimeStampedModel):
    class Outcome(models.TextChoices):
        SUCCESS = "success", "Success"
        FAILURE = "failure", "Failure"
        MFA_REQUIRED = "mfa_required", "MFA required"
        LOCKED = "locked", "Locked"

    user = models.ForeignKey(User, null=True, blank=True, on_delete=models.SET_NULL, related_name="login_events")
    email_attempted = models.EmailField(blank=True)
    outcome = models.CharField(max_length=20, choices=Outcome.choices)
    ip_hash = models.CharField(max_length=64, blank=True)
    user_agent = models.CharField(max_length=300, blank=True)
    country_code = models.CharField(max_length=2, blank=True)
    suspicious = models.BooleanField(default=False)

    class Meta:
        indexes = [models.Index(fields=["user", "created_at"]), models.Index(fields=["email_attempted", "created_at"])]


class ConsentRecord(TimeStampedModel):
    """Immutable record of a user's consent to a specific policy/purpose."""

    class Purpose(models.TextChoices):
        TERMS = "terms", "Terms of service"
        PRIVACY = "privacy", "Privacy policy"
        ADULT = "adult", "Adult eligibility confirmation"
        LOCATION = "location", "Location access"
        MARKETING = "marketing", "Marketing communications"
        DATA_PROCESSING = "data_processing", "Data processing"

    user = models.ForeignKey(User, on_delete=models.CASCADE, related_name="consents")
    purpose = models.CharField(max_length=40, choices=Purpose.choices)
    policy_version = models.CharField(max_length=40)
    granted = models.BooleanField()
    source = models.CharField(max_length=40, default="api")
    ip_hash = models.CharField(max_length=64, blank=True)
    user_agent = models.CharField(max_length=300, blank=True)
    revoked_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        indexes = [models.Index(fields=["user", "purpose", "created_at"])]
        constraints = [
            models.UniqueConstraint(
                fields=["user", "purpose", "policy_version"],
                condition=models.Q(revoked_at__isnull=True, granted=True),
                name="unique_active_consent",
            )
        ]
