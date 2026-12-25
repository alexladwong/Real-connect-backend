"""Serializers for authentication and account endpoints."""
from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import ValidationError as DjangoValidationError
from rest_framework import serializers

from apps.accounts.models import ConsentRecord, PasskeyCredential, User


def _validate_password(value: str) -> str:
    try:
        validate_password(value)
    except DjangoValidationError as exc:
        raise serializers.ValidationError(list(exc.messages))
    return value


class ConsentInputSerializer(serializers.Serializer):
    purpose = serializers.ChoiceField(choices=ConsentRecord.Purpose.choices)
    policy_version = serializers.CharField(max_length=40)
    granted = serializers.BooleanField()
    source = serializers.CharField(max_length=40, required=False, default="api")


class RegisterSerializer(serializers.Serializer):
    email = serializers.EmailField()
    password = serializers.CharField(write_only=True, min_length=12, max_length=128)
    display_name = serializers.CharField(max_length=80, required=False, allow_blank=True, default="")
    date_of_birth = serializers.DateField(required=False, allow_null=True)
    consents = ConsentInputSerializer(many=True, required=False, default=list)
    # Where to send the member after email verification (safe same-origin path).
    next = serializers.CharField(required=False, allow_blank=True, max_length=500)

    def validate_password(self, value):
        return _validate_password(value)

    def validate(self, attrs):
        dob = attrs.get("date_of_birth")
        if dob:
            from datetime import date

            today = date.today()
            age = today.year - dob.year - ((today.month, today.day) < (dob.month, dob.day))
            if age < 18:
                raise serializers.ValidationError({"date_of_birth": "You must be at least 18 years old."})
        return attrs


class LoginSerializer(serializers.Serializer):
    email = serializers.EmailField()
    password = serializers.CharField(write_only=True)


class GoogleLoginSerializer(serializers.Serializer):
    credential = serializers.CharField()


class EmailTokenSerializer(serializers.Serializer):
    token = serializers.CharField()


class PasswordResetRequestSerializer(serializers.Serializer):
    email = serializers.EmailField()


class PasswordResetConfirmSerializer(serializers.Serializer):
    token = serializers.CharField()
    new_password = serializers.CharField(write_only=True, min_length=12, max_length=128)

    def validate_new_password(self, value):
        return _validate_password(value)


class PasswordChangeSerializer(serializers.Serializer):
    current_password = serializers.CharField(write_only=True)
    new_password = serializers.CharField(write_only=True, min_length=12, max_length=128)

    def validate_new_password(self, value):
        return _validate_password(value)


class MFASetupResponseSerializer(serializers.Serializer):
    secret = serializers.CharField()
    otpauth_uri = serializers.CharField()
    qr_code = serializers.CharField()


class MFAVerifySerializer(serializers.Serializer):
    code = serializers.CharField(min_length=6, max_length=8)


class MFATokenSerializer(serializers.Serializer):
    mfa_token = serializers.CharField()
    code = serializers.CharField(min_length=6, max_length=8)


class SessionSerializer(serializers.Serializer):
    id = serializers.UUIDField()
    device_label = serializers.CharField()
    last_seen_at = serializers.DateTimeField()
    created_at = serializers.DateTimeField()
    current = serializers.SerializerMethodField()

    def get_current(self, obj) -> bool:
        request = self.context.get("request")
        if not request:
            return False
        return obj.session_key == request.session.session_key


class PasskeyRegisterOptionsSerializer(serializers.Serializer):
    name = serializers.CharField(max_length=80, required=False, allow_blank=True, default="")


class WebAuthnCredentialSerializer(serializers.Serializer):
    id = serializers.CharField()
    rawId = serializers.CharField()
    type = serializers.CharField()
    response = serializers.DictField()
    transports = serializers.ListField(child=serializers.CharField(), required=False, default=list)


class UserSerializer(serializers.ModelSerializer):
    class Meta:
        model = User
        fields = (
            "id",
            "email",
            "display_name",
            "status",
            "email_verified_at",
            "phone_verified_at",
            "mfa_enabled",
            "is_adult_confirmed",
            "date_of_birth",
            "created_at",
            "last_login",
        )
        read_only_fields = fields


class UserPrivateSerializer(UserSerializer):
    """Includes fields only the owner should see."""

    class Meta(UserSerializer.Meta):
        fields = UserSerializer.Meta.fields + ("phone",)


class PasskeySerializer(serializers.ModelSerializer):
    class Meta:
        model = PasskeyCredential
        fields = ("id", "name", "transports", "last_used_at", "created_at")
        read_only_fields = fields


class NeonAuthTokenSerializer(serializers.Serializer):
    """Short-lived EdDSA JWT minted by the branch's Neon Auth server."""

    token = serializers.CharField()
