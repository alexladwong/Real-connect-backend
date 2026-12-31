"""Business logic for accounts: registration, tokens, sessions, login events."""
import hashlib
import secrets
from datetime import timedelta
from urllib.parse import urlparse

from django.conf import settings
from django.contrib.auth import login as django_login
from django.contrib.auth import logout as django_logout
from django.core.signing import BadSignature, SignatureExpired, TimestampSigner
from django.db import transaction
from django.utils import timezone

from apps.accounts.models import (
    AccountStatus,
    ConsentRecord,
    EmailVerification,
    LoginEvent,
    PasswordReset,
    User,
    UserSession,
)
from apps.common.utils import get_client_ip

EMAIL_VERIFICATION_TTL = timedelta(hours=24)
PASSWORD_RESET_TTL = timedelta(hours=1)
WS_TOKEN_TTL_SECONDS = 300
MFA_PENDING_TTL_SECONDS = 300


def totp_qr_data_uri(provisioning_uri: str) -> str:
    """Render an otpauth provisioning URI as an inline SVG QR data URI."""
    import io
    from urllib.parse import quote

    import qrcode
    import qrcode.image.svg

    qr = qrcode.QRCode(box_size=8, border=2)
    qr.add_data(provisioning_uri)
    qr.make(fit=True)
    img = qr.make_image(image_factory=qrcode.image.svg.SvgPathImage)
    buf = io.BytesIO()
    img.save(buf)
    return "data:image/svg+xml;utf8," + quote(buf.getvalue().decode("utf-8"))


def _hash_token(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


_AUTH_PATH_PREFIXES = (
    "/sign-in", "/register", "/forgot-password", "/reset-password", "/verify-email",
)


def safe_next_path(value: str | None) -> str:
    """Only same-origin absolute paths survive; auth pages are rejected to avoid loops."""
    value = (value or "").strip()
    if not value or not value.startswith("/") or value.startswith("//") or "\\" in value:
        return ""
    parsed = urlparse(value)
    if parsed.scheme or parsed.netloc:
        return ""
    if any(parsed.path == p or parsed.path.startswith(p + "/") for p in _AUTH_PATH_PREFIXES):
        return ""
    return value[:500]


def _client_ip_hash(request) -> str:
    ip = get_client_ip(request)
    if not ip:
        return ""
    return hashlib.sha256(ip.encode()).hexdigest()


def _issue_token(model, user, ttl) -> str:
    """Create a single-use token; only its hash is persisted."""
    raw = secrets.token_urlsafe(32)
    model.objects.create(
        user=user,
        token_hash=_hash_token(raw),
        expires_at=timezone.now() + ttl,
    )
    return raw


def register_user(*, email: str, password: str, display_name: str = "",
                  date_of_birth=None, consents: list[dict] | None = None,
                  request=None, next_path: str = "") -> User:
    """Create a pending-verification account with consent records."""
    email = email.lower().strip()
    with transaction.atomic():
        if User.objects.filter(email=email).exists():
            from rest_framework.exceptions import ValidationError
            raise ValidationError({"email": "An account with this email already exists."})

        user = User.objects.create_user(
            email=email,
            password=password,
            display_name=display_name,
            date_of_birth=date_of_birth,
            is_adult_confirmed=bool(date_of_birth and _is_adult(date_of_birth)),
        )

        from apps.wallet.services import award_registration_reward
        award_registration_reward(user)

        for consent in consents or []:
            ConsentRecord.objects.create(
                user=user,
                purpose=consent["purpose"],
                policy_version=consent["policy_version"],
                granted=consent["granted"],
                source=consent.get("source", "api"),
                ip_hash=_client_ip_hash(request) if request else "",
                user_agent=(request.META.get("HTTP_USER_AGENT", "")[:300] if request else ""),
            )

        token = _issue_token(EmailVerification, user, EMAIL_VERIFICATION_TTL)
        transaction.on_commit(lambda: _send_verification_email(user, token, next_path))
    return user


def _is_adult(dob) -> bool:
    today = timezone.now().date()
    age = today.year - dob.year - ((today.month, today.day) < (dob.month, dob.day))
    return age >= 18


def _send_verification_email(user: User, token: str, next_path: str = "") -> None:
    from apps.accounts.tasks import send_verification_email
    send_verification_email.delay(str(user.id), token, next_path)


def verify_email(token: str) -> User:
    record = (
        EmailVerification.objects.select_related("user")
        .filter(token_hash=_hash_token(token), consumed_at__isnull=True)
        .order_by("-created_at")
        .first()
    )
    if not record or record.expires_at < timezone.now():
        from rest_framework.exceptions import ValidationError
        raise ValidationError({"token": "Invalid or expired verification token."})

    with transaction.atomic():
        record.consumed_at = timezone.now()
        record.save(update_fields=["consumed_at"])
        user = record.user
        user.email_verified_at = timezone.now()
        if user.status == AccountStatus.PENDING_VERIFICATION and user.is_adult_confirmed:
            user.status = AccountStatus.ACTIVE
        user.save(update_fields=["email_verified_at", "status"])
    return user


def resend_verification_email(user: User, next_path: str = "") -> None:
    token = _issue_token(EmailVerification, user, EMAIL_VERIFICATION_TTL)
    _send_verification_email(user, token, next_path)


def request_password_reset(email: str) -> None:
    """Always succeeds silently to prevent account enumeration."""
    user = User.objects.filter(email=email.lower().strip()).first()
    if user and user.can_authenticate:
        token = _issue_token(PasswordReset, user, PASSWORD_RESET_TTL)
        from apps.accounts.tasks import send_password_reset_email
        send_password_reset_email.delay(str(user.id), token)


def confirm_password_reset(token: str, new_password: str) -> User:
    record = (
        PasswordReset.objects.select_related("user")
        .filter(token_hash=_hash_token(token), consumed_at__isnull=True)
        .order_by("-created_at")
        .first()
    )
    if not record or record.expires_at < timezone.now():
        from rest_framework.exceptions import ValidationError
        raise ValidationError({"token": "Invalid or expired reset token."})

    from django.contrib.auth.password_validation import validate_password
    from django.core.exceptions import ValidationError as DjangoValidationError

    try:
        validate_password(new_password, user=record.user)
    except DjangoValidationError as exc:
        from rest_framework.exceptions import ValidationError as DRFValidationError
        raise DRFValidationError({"new_password": list(exc.messages)})

    with transaction.atomic():
        record.consumed_at = timezone.now()
        record.save(update_fields=["consumed_at"])
        record.user.set_password(new_password)
        record.user.save(update_fields=["password"])
        # Revoke all sessions after a password change.
        record.user.sessions.filter(is_active=True).update(
            is_active=False, revoked_at=timezone.now()
        )
    return record.user


def record_login_event(*, user, email_attempted: str, outcome: str,
                       request=None, suspicious: bool = False) -> None:
    LoginEvent.objects.create(
        user=user,
        email_attempted=email_attempted or "",
        outcome=outcome,
        ip_hash=_client_ip_hash(request) if request else "",
        user_agent=(request.META.get("HTTP_USER_AGENT", "")[:300] if request else ""),
        suspicious=suspicious,
    )


def create_user_session(request, user: User) -> UserSession:
    session = UserSession.objects.create(
        user=user,
        session_key=request.session.session_key or "",
        device_label=request.META.get("HTTP_USER_AGENT", "")[:120],
        ip_hash=_client_ip_hash(request),
        user_agent=request.META.get("HTTP_USER_AGENT", "")[:300],
    )
    return session


def establish_session(request, user: User) -> None:
    """Log the user in via Django's session auth and record a UserSession."""
    if not getattr(user, "backend", None):
        user.backend = "apps.accounts.backends.EmailBackend"
    django_login(request, user)
    request.session.cycle_key()
    session = create_user_session(request, user)
    request.user_session = session


def terminate_session(request) -> None:
    session_key = request.session.session_key
    if session_key:
        UserSession.objects.filter(session_key=session_key, is_active=True).update(
            is_active=False, revoked_at=timezone.now()
        )
    django_logout(request)


def revoke_all_sessions(user: User, *, except_session_key: str | None = None) -> int:
    qs = user.sessions.filter(is_active=True)
    if except_session_key:
        qs = qs.exclude(session_key=except_session_key)
    return qs.update(is_active=False, revoked_at=timezone.now())


def has_active_staff_role(user: User) -> bool:
    return user.staff_roles.filter(is_active=True).exists()


def staff_mfa_required(user: User) -> bool:
    """Staff members must complete MFA before a session is established."""
    if not getattr(settings, "REQUIRE_MFA_FOR_STAFF", True):
        return False
    return user.is_staff_user or has_active_staff_role(user)


def sign_mfa_token(user: User) -> str:
    signer = TimestampSigner(salt="mfa-pending")
    return signer.sign(str(user.id))


def verify_mfa_token(token: str) -> User | None:
    signer = TimestampSigner(salt="mfa-pending")
    try:
        user_id = signer.unsign(token, max_age=MFA_PENDING_TTL_SECONDS)
    except (BadSignature, SignatureExpired):
        return None
    return User.objects.filter(id=user_id).first()


def sign_ws_token(user: User) -> str:
    """Short-lived token for WebSocket auth (session cookies can't cross origins)."""
    signer = TimestampSigner(salt="ws-auth")
    return signer.sign(str(user.id))


def verify_ws_token(token: str) -> User | None:
    signer = TimestampSigner(salt="ws-auth")
    try:
        user_id = signer.unsign(token, max_age=WS_TOKEN_TTL_SECONDS)
    except (BadSignature, SignatureExpired):
        return None
    return User.objects.filter(id=user_id).first()


def has_active_consent(user: User, purpose: str) -> bool:
    return ConsentRecord.objects.filter(
        user=user, purpose=purpose, granted=True, revoked_at__isnull=True
    ).exists()


# ---------------------------------------------------------------------------
# Google Sign-In (ID-token verification)
# ---------------------------------------------------------------------------

GOOGLE_TOKENINFO_URL = "https://oauth2.googleapis.com/tokeninfo"
GOOGLE_ISSUERS = {"accounts.google.com", "https://accounts.google.com"}


def verify_google_credential(credential: str) -> dict:
    """Validate a Google ID token via the tokeninfo endpoint.

    Returns the token claims on success; raises ValidationError otherwise.
    """
    import httpx
    from django.conf import settings
    from rest_framework.exceptions import ValidationError

    if not settings.GOOGLE_CLIENT_ID:
        raise ValidationError({"credential": "Google sign-in is not configured."})
    try:
        resp = httpx.get(
            GOOGLE_TOKENINFO_URL,
            params={"id_token": credential},
            timeout=5.0,
        )
    except httpx.HTTPError:
        raise ValidationError({"credential": "Could not reach Google. Please try again."})
    if resp.status_code != 200:
        raise ValidationError({"credential": "Invalid Google credential."})
    claims = resp.json()
    if claims.get("aud") != settings.GOOGLE_CLIENT_ID or claims.get("iss") not in GOOGLE_ISSUERS:
        raise ValidationError({"credential": "Invalid Google credential."})
    if str(claims.get("email_verified", "")).lower() != "true":
        raise ValidationError({"email": "Your Google account email is not verified."})
    return claims


def login_or_register_google(*, credential: str, request) -> User:
    """Verify a Google ID token, then sign in — registering the account if needed."""
    from rest_framework.exceptions import ValidationError

    claims = verify_google_credential(credential)
    email = (claims.get("email") or "").lower().strip()
    if not email:
        raise ValidationError({"credential": "Google account did not provide an email."})

    user = User.objects.filter(email=email).first()
    if user is None:
        with transaction.atomic():
            user = User.objects.create_user(
                email=email,
                password=None,
                display_name=claims.get("name", "")[:80],
            )
            from apps.wallet.services import award_registration_reward
            award_registration_reward(user)
    if not user.email_verified_at:
        user.email_verified_at = timezone.now()
    if (
        user.status == AccountStatus.PENDING_VERIFICATION
        and user.is_adult_confirmed
    ):
        user.status = AccountStatus.ACTIVE
    user.save(update_fields=["email_verified_at", "status"])

    if not user.can_authenticate:
        raise ValidationError({"credential": "This account cannot sign in."})

    return user
