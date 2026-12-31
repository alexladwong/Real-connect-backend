"""Authentication and account views."""
import logging

import pyotp
from django.conf import settings
from django.contrib.auth import authenticate
from django.core.cache import cache
from django.utils import timezone
from rest_framework import serializers, status
from rest_framework.permissions import AllowAny

from apps.common.permissions import IsActiveAccount
from rest_framework.response import Response
from rest_framework.throttling import ScopedRateThrottle

from apps.accounts import services
from apps.accounts.neon_auth import (
    NeonAuthError,
    link_neon_identity,
    login_with_neon_identity,
)
from apps.accounts.models import MFADevice, PasskeyCredential
from apps.accounts.serializers import (
    EmailTokenSerializer,
    GoogleLoginSerializer,
    LoginSerializer,
    MFATokenSerializer,
    MFASetupResponseSerializer,
    MFAVerifySerializer,
    NeonAuthTokenSerializer,
    PasskeyRegisterOptionsSerializer,
    PasskeySerializer,
    PasswordChangeSerializer,
    PasswordResetConfirmSerializer,
    PasswordResetRequestSerializer,
    RegisterSerializer,
    SessionSerializer,
    UserPrivateSerializer,
    WebAuthnCredentialSerializer,
)
from drf_spectacular.utils import extend_schema, inline_serializer

from apps.common.pagination import api_response
from apps.common.api_view import ApiView
from apps.common.schema import created, ok

logger = logging.getLogger(__name__)

PASSKEY_CHALLENGE_TTL = 300


def _user_env(name):
    return ok(
        inline_serializer(f"{name}Data", {"user": UserPrivateSerializer()}),
        f"{name}Response",
    )


LOGIN_DATA = inline_serializer(
    "LoginData",
    {
        "user": UserPrivateSerializer(required=False),
        "mfa_required": serializers.BooleanField(required=False),
        "mfa_token": serializers.CharField(required=False),
    },
)

REGISTER_DATA = inline_serializer(
    "RegisterData",
    {
        "id": serializers.UUIDField(),
        "email": serializers.EmailField(),
        "status": serializers.CharField(),
    },
)


class RegisterView(ApiView):
    serializer_class = RegisterSerializer
    permission_classes = [AllowAny]
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = "auth"

    @extend_schema(responses=created(REGISTER_DATA, "RegisterResponse"))
    def post(self, request):
        serializer = RegisterSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data
        user = services.register_user(
            email=data["email"],
            password=data["password"],
            display_name=data.get("display_name", ""),
            date_of_birth=data.get("date_of_birth"),
            consents=data.get("consents", []),
            request=request,
            next_path=services.safe_next_path(data.get("next", "")),
        )
        return api_response(
            {"id": str(user.id), "email": user.email, "status": user.status},
            message="Registration successful. Check your email to verify your account.",
            status=status.HTTP_201_CREATED,
        )


class LoginView(ApiView):
    serializer_class = LoginSerializer
    permission_classes = [AllowAny]
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = "auth"

    @extend_schema(responses=ok(LOGIN_DATA, "LoginResponse"))
    def post(self, request):
        serializer = LoginSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        email = serializer.validated_data["email"].lower()
        password = serializer.validated_data["password"]

        user = authenticate(request, username=email, password=password)
        if user is None:
            services.record_login_event(
                user=None, email_attempted=email,
                outcome="failure", request=request,
            )
            return Response(
                {"error": {"code": "invalid_credentials", "message": "Invalid email or password."}},
                status=status.HTTP_401_UNAUTHORIZED,
            )

        if not user.can_authenticate:
            services.record_login_event(
                user=user, email_attempted=email,
                outcome="locked", request=request,
            )
            return Response(
                {"error": {"code": "account_unavailable", "message": "This account cannot sign in."}},
                status=status.HTTP_403_FORBIDDEN,
            )

        if not user.mfa_enabled and services.staff_mfa_required(user):
            services.record_login_event(
                user=user, email_attempted=email,
                outcome="mfa_required", request=request,
            )
            return api_response(
                {"mfa_setup_required": True, "mfa_token": services.sign_mfa_token(user)},
                status=status.HTTP_200_OK,
            )

        if user.mfa_enabled:
            services.record_login_event(
                user=user, email_attempted=email,
                outcome="mfa_required", request=request,
            )
            return api_response(
                {"mfa_required": True, "mfa_token": services.sign_mfa_token(user)},
                status=status.HTTP_200_OK,
            )

        services.establish_session(request, user)
        services.record_login_event(
            user=user, email_attempted=email,
            outcome="success", request=request,
        )
        return api_response({"user": UserPrivateSerializer(user).data})


class GoogleAuthConfigView(ApiView):
    """Expose the public Google OAuth client configuration to the web client."""

    permission_classes = [AllowAny]

    def get(self, request):
        response = api_response(
            {
                "enabled": bool(settings.GOOGLE_CLIENT_ID),
                # OAuth client IDs are public identifiers, never client secrets.
                "client_id": settings.GOOGLE_CLIENT_ID or None,
            }
        )
        response["Cache-Control"] = "no-store"
        return response


class GoogleLoginView(ApiView):
    serializer_class = GoogleLoginSerializer
    permission_classes = [AllowAny]
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = "auth"

    @extend_schema(responses=_user_env("GoogleLogin"))
    def post(self, request):
        serializer = GoogleLoginSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        user = services.login_or_register_google(
            credential=serializer.validated_data["credential"], request=request
        )
        if not user.mfa_enabled and services.staff_mfa_required(user):
            services.record_login_event(
                user=user, email_attempted=user.email,
                outcome="mfa_required", request=request,
            )
            return api_response(
                {"mfa_setup_required": True, "mfa_token": services.sign_mfa_token(user)},
                status=status.HTTP_200_OK,
            )
        if user.mfa_enabled:
            services.record_login_event(
                user=user, email_attempted=user.email,
                outcome="mfa_required", request=request,
            )
            return api_response(
                {"mfa_required": True, "mfa_token": services.sign_mfa_token(user)},
                status=status.HTTP_200_OK,
            )
        services.establish_session(request, user)
        services.record_login_event(
            user=user, email_attempted=user.email, outcome="success", request=request,
        )
        return api_response({"user": UserPrivateSerializer(user).data})


class NeonAuthLoginView(ApiView):
    """Sign in with a Neon Auth JWT linked to an existing Real-Connect account."""

    serializer_class = NeonAuthTokenSerializer
    permission_classes = [AllowAny]
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = "auth"

    @extend_schema(
        request=NeonAuthTokenSerializer,
        responses=_user_env("NeonAuthLogin"),
    )
    def post(self, request):
        serializer = NeonAuthTokenSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        try:
            user = login_with_neon_identity(serializer.validated_data["token"], request)
        except NeonAuthError as exc:
            return Response(
                {"error": {"code": exc.code, "message": str(exc)}},
                status=exc.status,
            )
        if user is None:
            return Response(
                {
                    "error": {
                        "code": "neon_not_linked",
                        "message": (
                            "No Real-Connect account is linked to this Neon Auth identity. "
                            "Sign in with your existing email and password, then link Neon Auth."
                        ),
                    }
                },
                status=status.HTTP_401_UNAUTHORIZED,
            )
        services.record_login_event(
            user=user, email_attempted=user.email, outcome="success", request=request
        )
        return api_response({"user": UserPrivateSerializer(user).data})


class NeonAuthLinkView(ApiView):
    """Link a Neon Auth identity to the currently signed-in account."""

    serializer_class = NeonAuthTokenSerializer
    permission_classes = [IsActiveAccount]

    @extend_schema(
        request=NeonAuthTokenSerializer,
        responses=_user_env("NeonAuthLink"),
    )
    def post(self, request):
        serializer = NeonAuthTokenSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        try:
            user = link_neon_identity(request.user, serializer.validated_data["token"])
        except NeonAuthError as exc:
            return Response(
                {"error": {"code": exc.code, "message": str(exc)}},
                status=exc.status,
            )
        return api_response(
            {"user": UserPrivateSerializer(user).data},
            message="Neon Auth linked to your account.",
        )


class LogoutView(ApiView):
    permission_classes = [IsActiveAccount]

    @extend_schema(responses=ok(name="LogoutResponse"))
    def post(self, request):
        services.terminate_session(request)
        return api_response(message="Logged out.")


class WsTokenView(ApiView):
    """Issues a short-lived signed token for WebSocket authentication.

    The web frontend reaches the API through a same-origin proxy, so its
    session cookie lives on the frontend domain and is never sent to the
    WebSocket origin. This token lets Channels authenticate the upgrade
    without weakening session-cookie CSRF protections.
    """

    permission_classes = [IsActiveAccount]

    def get(self, request):
        return api_response(
            {
                "token": services.sign_ws_token(request.user),
                "expires_in": services.WS_TOKEN_TTL_SECONDS,
            }
        )


class MeView(ApiView):
    permission_classes = [IsActiveAccount]

    @extend_schema(responses=_user_env("MeGet"))
    def get(self, request):
        return api_response({"user": UserPrivateSerializer(request.user).data})

    @extend_schema(
        request=inline_serializer(
            "MeUpdate",
            {
                "display_name": serializers.CharField(required=False, max_length=80),
                "date_of_birth": serializers.DateField(required=False, allow_null=True),
                "phone": serializers.CharField(required=False, max_length=32, allow_blank=True),
            },
        ),
        responses=_user_env("MePatch"),
    )
    def patch(self, request):
        user = request.user
        allowed = {"display_name", "date_of_birth", "phone"}
        changed = allowed & set(request.data.keys())
        if "phone" in changed and request.data["phone"] != user.phone:
            user.phone_verified_at = None
            changed.add("phone_verified_at")
        for field in allowed:
            if field in request.data:
                setattr(user, field, request.data[field])
        user.save(update_fields=list(changed))
        return api_response({"user": UserPrivateSerializer(user).data})


class VerifyEmailView(ApiView):
    serializer_class = EmailTokenSerializer
    permission_classes = [AllowAny]
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = "auth"

    @extend_schema(responses=_user_env("VerifyEmail"))
    def post(self, request):
        serializer = EmailTokenSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        user = services.verify_email(serializer.validated_data["token"])
        return api_response(
            {"user": UserPrivateSerializer(user).data},
            message="Email verified.",
        )


class ResendVerificationView(ApiView):
    permission_classes = [IsActiveAccount]
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = "auth"

    @extend_schema(responses=ok(name="ResendVerificationResponse"))
    def post(self, request):
        if request.user.email_verified_at:
            return api_response(message="Email already verified.")
        next_raw = request.data.get("next", "") if isinstance(request.data, dict) else ""
        services.resend_verification_email(
            request.user, services.safe_next_path(next_raw)
        )
        return api_response(message="Verification email sent.")


class PasswordResetRequestView(ApiView):
    serializer_class = PasswordResetRequestSerializer
    permission_classes = [AllowAny]
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = "auth"

    @extend_schema(responses=ok(name="PasswordResetRequestResponse"))
    def post(self, request):
        serializer = PasswordResetRequestSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        services.request_password_reset(serializer.validated_data["email"])
        return api_response(message="If the account exists, a reset email has been sent.")


class PasswordResetConfirmView(ApiView):
    serializer_class = PasswordResetConfirmSerializer
    permission_classes = [AllowAny]
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = "auth"

    @extend_schema(responses=_user_env("PasswordResetConfirm"))
    def post(self, request):
        serializer = PasswordResetConfirmSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data
        user = services.confirm_password_reset(data["token"], data["new_password"])
        return api_response(
            {"user": UserPrivateSerializer(user).data},
            message="Password updated. Please sign in again.",
        )


class PasswordChangeView(ApiView):
    serializer_class = PasswordChangeSerializer
    permission_classes = [IsActiveAccount]

    @extend_schema(responses=ok(name="PasswordChangeResponse"))
    def post(self, request):
        serializer = PasswordChangeSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data
        user = request.user
        if not user.check_password(data["current_password"]):
            return Response(
                {"error": {"code": "invalid_password", "message": "Current password is incorrect."}},
                status=status.HTTP_400_BAD_REQUEST,
            )
        user.set_password(data["new_password"])
        user.save(update_fields=["password"])
        services.revoke_all_sessions(user, except_session_key=request.session.session_key)
        from apps.accounts.tasks import send_security_notification
        transaction_note = "Your password was changed."
        send_security_notification.delay(str(user.id), "Password changed", transaction_note)
        return api_response(message="Password changed. Other sessions have been signed out.")


class MFAVerifyView(ApiView):
    serializer_class = MFATokenSerializer
    """Second factor during login."""

    permission_classes = [AllowAny]
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = "auth"

    @extend_schema(responses=_user_env("MFAVerify"))
    def post(self, request):
        serializer = MFATokenSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data
        user = services.verify_mfa_token(data["mfa_token"])
        if not user or not user.can_authenticate:
            return Response(
                {"error": {"code": "invalid_mfa_token", "message": "MFA challenge expired. Sign in again."}},
                status=status.HTTP_401_UNAUTHORIZED,
            )
        device = user.mfa_devices.filter(is_active=True).first()
        if not device or not pyotp.TOTP(device.secret).verify(data["code"], valid_window=1):
            services.record_login_event(
                user=user, email_attempted=user.email,
                outcome="failure", request=request, suspicious=True,
            )
            return Response(
                {"error": {"code": "invalid_mfa_code", "message": "Invalid authentication code."}},
                status=status.HTTP_401_UNAUTHORIZED,
            )
        device.last_used_at = timezone.now()
        device.save(update_fields=["last_used_at"])
        services.establish_session(request, user)
        services.record_login_event(
            user=user, email_attempted=user.email,
            outcome="success", request=request,
        )
        return api_response({"user": UserPrivateSerializer(user).data})


class MFASetupView(ApiView):
    permission_classes = [IsActiveAccount]

    @extend_schema(responses=ok(MFASetupResponseSerializer(), "MFASetupResponse"))
    def post(self, request):
        user = request.user
        if user.mfa_enabled:
            return Response(
                {"error": {"code": "mfa_enabled", "message": "MFA is already enabled."}},
                status=status.HTTP_400_BAD_REQUEST,
            )
        secret = pyotp.random_base32()
        device, _ = MFADevice.objects.update_or_create(
            user=user,
            name="Authenticator",
            defaults={"secret": secret, "is_active": False},
        )
        uri = pyotp.TOTP(secret).provisioning_uri(name=user.email, issuer_name="Real-Connect")
        resp = api_response(MFASetupResponseSerializer({
            "secret": secret,
            "otpauth_uri": uri,
            "qr_code": services.totp_qr_data_uri(uri),
        }).data)
        # The QR/secret are enrollment credentials — never cache them.
        resp["Cache-Control"] = "no-store"
        return resp


class MFAEnableView(ApiView):
    serializer_class = MFAVerifySerializer
    permission_classes = [IsActiveAccount]

    @extend_schema(responses=ok(name="MFAEnableResponse"))
    def post(self, request):
        serializer = MFAVerifySerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        user = request.user
        device = user.mfa_devices.filter(name="Authenticator").first()
        if not device or not pyotp.TOTP(device.secret).verify(serializer.validated_data["code"], valid_window=1):
            return Response(
                {"error": {"code": "invalid_mfa_code", "message": "Invalid authentication code."}},
                status=status.HTTP_400_BAD_REQUEST,
            )
        device.is_active = True
        device.save(update_fields=["is_active"])
        user.mfa_enabled = True
        user.save(update_fields=["mfa_enabled"])
        return api_response(message="MFA enabled.")


class StaffMFASetupSerializer(serializers.Serializer):
    mfa_token = serializers.CharField()


class StaffMFASetupView(ApiView):
    """Issue a TOTP secret for a staff member who reached login without MFA.

    The mfa_token proves password authentication already succeeded; this only
    bootstraps the second factor. The device stays inactive until verified.
    """

    serializer_class = StaffMFASetupSerializer
    permission_classes = [AllowAny]
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = "auth"

    @extend_schema(responses=ok(MFASetupResponseSerializer(), "StaffMFASetupResponse"))
    def post(self, request):
        serializer = StaffMFASetupSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        user = services.verify_mfa_token(serializer.validated_data["mfa_token"])
        if (
            not user
            or not user.can_authenticate
            or user.mfa_enabled
            or not services.staff_mfa_required(user)
        ):
            return Response(
                {"error": {"code": "invalid_mfa_token", "message": "MFA challenge expired. Sign in again."}},
                status=status.HTTP_401_UNAUTHORIZED,
            )
        secret = pyotp.random_base32()
        MFADevice.objects.update_or_create(
            user=user,
            name="Authenticator",
            defaults={"secret": secret, "is_active": False},
        )
        uri = pyotp.TOTP(secret).provisioning_uri(name=user.email, issuer_name="Real-Connect")
        resp = api_response({
            "secret": secret,
            "otpauth_uri": uri,
            "qr_code": services.totp_qr_data_uri(uri),
        })
        resp["Cache-Control"] = "no-store"
        return resp


class StaffMFAEnableView(ApiView):
    serializer_class = MFATokenSerializer
    permission_classes = [AllowAny]
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = "auth"

    @extend_schema(responses=_user_env("StaffMFAEnable"))
    def post(self, request):
        serializer = MFATokenSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data
        user = services.verify_mfa_token(data["mfa_token"])
        if not user or not user.can_authenticate or user.mfa_enabled:
            return Response(
                {"error": {"code": "invalid_mfa_token", "message": "MFA challenge expired. Sign in again."}},
                status=status.HTTP_401_UNAUTHORIZED,
            )
        device = user.mfa_devices.filter(name="Authenticator").first()
        if not device or not pyotp.TOTP(device.secret).verify(data["code"], valid_window=1):
            services.record_login_event(
                user=user, email_attempted=user.email,
                outcome="failure", request=request, suspicious=True,
            )
            return Response(
                {"error": {"code": "invalid_mfa_code", "message": "Invalid authentication code."}},
                status=status.HTTP_401_UNAUTHORIZED,
            )
        device.is_active = True
        device.save(update_fields=["is_active"])
        user.mfa_enabled = True
        user.save(update_fields=["mfa_enabled"])
        services.establish_session(request, user)
        services.record_login_event(
            user=user, email_attempted=user.email, outcome="success", request=request,
        )
        return api_response({"user": UserPrivateSerializer(user).data})


class MFADisableView(ApiView):
    serializer_class = MFAVerifySerializer
    permission_classes = [IsActiveAccount]

    @extend_schema(responses=ok(name="MFADisableResponse"))
    def post(self, request):
        serializer = MFAVerifySerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        user = request.user
        device = user.mfa_devices.filter(is_active=True).first()
        if not device or not pyotp.TOTP(device.secret).verify(serializer.validated_data["code"], valid_window=1):
            return Response(
                {"error": {"code": "invalid_mfa_code", "message": "Invalid authentication code."}},
                status=status.HTTP_400_BAD_REQUEST,
            )
        user.mfa_devices.update(is_active=False)
        user.mfa_enabled = False
        user.save(update_fields=["mfa_enabled"])
        return api_response(message="MFA disabled.")


class SessionListView(ApiView):
    permission_classes = [IsActiveAccount]

    @extend_schema(
        responses=ok(
            inline_serializer(
                "SessionListData",
                {"sessions": SessionSerializer(many=True)},
            ),
            "SessionListResponse",
        )
    )
    def get(self, request):
        sessions = request.user.sessions.filter(is_active=True).order_by("-last_seen_at")
        return api_response({"sessions": SessionSerializer(sessions, many=True, context={"request": request}).data})


class SessionRevokeView(ApiView):
    permission_classes = [IsActiveAccount]

    @extend_schema(responses=ok(name="SessionRevokeResponse"))
    def delete(self, request, session_id):
        session = request.user.sessions.filter(id=session_id, is_active=True).first()
        if not session:
            return Response(
                {"error": {"code": "not_found", "message": "Session not found."}},
                status=status.HTTP_404_NOT_FOUND,
            )
        session.revoke()
        return api_response(message="Session revoked.")


class SessionRevokeAllView(ApiView):
    permission_classes = [IsActiveAccount]

    @extend_schema(
        responses=ok(
            inline_serializer("SessionRevokeAllData", {"revoked": serializers.IntegerField()}),
            "SessionRevokeAllResponse",
        )
    )
    def post(self, request):
        count = services.revoke_all_sessions(
            request.user, except_session_key=request.session.session_key
        )
        return api_response({"revoked": count}, message="All other sessions revoked.")


# ---------------------------------------------------------------------------
# Passkeys (WebAuthn)
# ---------------------------------------------------------------------------

def _rp_id() -> str:
    from urllib.parse import urlparse
    return urlparse(settings.API_BASE_URL).hostname or "localhost"


def _expected_origin() -> str:
    return settings.API_BASE_URL.rstrip("/")


class PasskeyRegisterOptionsView(ApiView):
    serializer_class = PasskeyRegisterOptionsSerializer
    permission_classes = [IsActiveAccount]

    @extend_schema(
        responses=ok(
            inline_serializer(
                "PasskeyRegisterOptionsData",
                {
                    "options": serializers.DictField(),
                    "name": serializers.CharField(),
                },
            ),
            "PasskeyRegisterOptionsResponse",
        )
    )
    def post(self, request):
        if not settings.PASSKEY_ENABLED:
            return Response(
                {"error": {"code": "passkey_disabled", "message": "Passkeys are not enabled."}},
                status=status.HTTP_400_BAD_REQUEST,
            )
        from webauthn.helpers import base64url_to_bytes, options_to_json
        from webauthn.helpers.structs import PublicKeyCredentialDescriptor
        from webauthn.registration.generate_registration_options import (
            generate_registration_options,
        )

        serializer = PasskeyRegisterOptionsSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)

        exclude = [
            PublicKeyCredentialDescriptor(id=base64url_to_bytes(c.credential_id))
            for c in request.user.passkeys.all()
        ]
        options = generate_registration_options(
            rp_id=_rp_id(),
            rp_name="Real-Connect",
            user_id=str(request.user.id).encode(),
            user_name=request.user.email,
            user_display_name=request.user.display_name or request.user.email,
            exclude_credentials=exclude,
        )
        cache.set(f"passkey_reg:{request.user.id}", options.challenge, PASSKEY_CHALLENGE_TTL)
        return api_response({
            "options": options_to_json(options),
            "name": serializer.validated_data["name"],
        })


class PasskeyRegisterVerifyView(ApiView):
    serializer_class = WebAuthnCredentialSerializer
    permission_classes = [IsActiveAccount]

    @extend_schema(responses=created(name="PasskeyRegisterVerifyResponse"))
    def post(self, request):
        serializer = WebAuthnCredentialSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)

        from webauthn.helpers import bytes_to_base64url
        from webauthn.registration.verify_registration_response import (
            verify_registration_response,
        )

        challenge = cache.get(f"passkey_reg:{request.user.id}")
        if not challenge:
            return Response(
                {"error": {"code": "challenge_expired", "message": "Registration challenge expired. Restart."}},
                status=status.HTTP_400_BAD_REQUEST,
            )
        try:
            verification = verify_registration_response(
                credential=serializer.validated_data,
                expected_challenge=challenge,
                expected_origin=_expected_origin(),
                expected_rp_id=_rp_id(),
                require_user_verification=False,
            )
        except Exception:
            logger.warning("Passkey registration verification failed", exc_info=True)
            return Response(
                {"error": {"code": "verification_failed", "message": "Passkey verification failed."}},
                status=status.HTTP_400_BAD_REQUEST,
            )

        PasskeyCredential.objects.create(
            user=request.user,
            credential_id=bytes_to_base64url(verification.credential_id),
            public_key=bytes_to_base64url(verification.credential_public_key),
            sign_count=verification.sign_count,
            transports=serializer.validated_data.get("transports", []),
            name=request.data.get("name", ""),
        )
        cache.delete(f"passkey_reg:{request.user.id}")
        return api_response(message="Passkey registered.", status=status.HTTP_201_CREATED)


class PasskeyListView(ApiView):
    permission_classes = [IsActiveAccount]

    @extend_schema(
        responses=ok(
            inline_serializer(
                "PasskeyListData",
                {"passkeys": PasskeySerializer(many=True)},
            ),
            "PasskeyListResponse",
        )
    )
    def get(self, request):
        passkeys = request.user.passkeys.order_by("-created_at")
        return api_response({"passkeys": PasskeySerializer(passkeys, many=True).data})

    @extend_schema(responses=ok(name="PasskeyDeleteResponse"))
    def delete(self, request, passkey_id):
        deleted, _ = request.user.passkeys.filter(id=passkey_id).delete()
        if not deleted:
            return Response(
                {"error": {"code": "not_found", "message": "Passkey not found."}},
                status=status.HTTP_404_NOT_FOUND,
            )
        return api_response(message="Passkey removed.")


class PasskeyAuthOptionsView(ApiView):
    permission_classes = [AllowAny]
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = "auth"

    @extend_schema(
        responses=ok(
            inline_serializer(
                "PasskeyAuthOptionsData",
                {
                    "options": serializers.DictField(),
                    "state": serializers.CharField(),
                },
            ),
            "PasskeyAuthOptionsResponse",
        )
    )
    def post(self, request):
        import uuid as _uuid

        from webauthn.authentication.generate_authentication_options import (
            generate_authentication_options,
        )
        from webauthn.helpers import base64url_to_bytes, options_to_json
        from webauthn.helpers.structs import PublicKeyCredentialDescriptor, UserVerificationRequirement

        allow_credentials = [
            PublicKeyCredentialDescriptor(id=base64url_to_bytes(c.credential_id))
            for c in PasskeyCredential.objects.all()
        ]
        options = generate_authentication_options(
            rp_id=_rp_id(),
            allow_credentials=allow_credentials,
            user_verification=UserVerificationRequirement.PREFERRED,
        )
        state = str(_uuid.uuid4())
        cache.set(f"passkey_auth:{state}", options.challenge, PASSKEY_CHALLENGE_TTL)
        return api_response({"options": options_to_json(options), "state": state})


class PasskeyAuthVerifyView(ApiView):
    serializer_class = WebAuthnCredentialSerializer
    permission_classes = [AllowAny]
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = "auth"

    @extend_schema(responses=_user_env("PasskeyAuthVerify"))
    def post(self, request):
        serializer = WebAuthnCredentialSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        state = request.data.get("state", "")
        challenge = cache.get(f"passkey_auth:{state}") if state else None
        if not challenge:
            return Response(
                {"error": {"code": "challenge_expired", "message": "Authentication challenge expired. Restart."}},
                status=status.HTTP_400_BAD_REQUEST,
            )

        from webauthn.authentication.verify_authentication_response import (
            verify_authentication_response,
        )
        from webauthn.helpers import base64url_to_bytes

        passkey = PasskeyCredential.objects.select_related("user").filter(
            credential_id=serializer.validated_data["id"]
        ).first()
        if not passkey or not passkey.user.can_authenticate:
            services.record_login_event(
                user=passkey.user if passkey else None,
                email_attempted=passkey.user.email if passkey else "",
                outcome="failure", request=request,
            )
            return Response(
                {"error": {"code": "invalid_credential", "message": "Passkey not recognized."}},
                status=status.HTTP_401_UNAUTHORIZED,
            )

        try:
            verification = verify_authentication_response(
                credential=serializer.validated_data,
                expected_challenge=challenge,
                expected_origin=_expected_origin(),
                expected_rp_id=_rp_id(),
                credential_public_key=base64url_to_bytes(passkey.public_key),
                credential_current_sign_count=passkey.sign_count,
                require_user_verification=False,
            )
        except Exception:
            logger.warning("Passkey authentication verification failed", exc_info=True)
            services.record_login_event(
                user=passkey.user, email_attempted=passkey.user.email,
                outcome="failure", request=request, suspicious=True,
            )
            return Response(
                {"error": {"code": "verification_failed", "message": "Passkey verification failed."}},
                status=status.HTTP_401_UNAUTHORIZED,
            )

        passkey.sign_count = verification.new_sign_count
        passkey.last_used_at = timezone.now()
        passkey.save(update_fields=["sign_count", "last_used_at"])
        cache.delete(f"passkey_auth:{state}")
        services.establish_session(request, passkey.user)
        services.record_login_event(
            user=passkey.user, email_attempted=passkey.user.email,
            outcome="success", request=request,
        )
        return api_response({"user": UserPrivateSerializer(passkey.user).data})
