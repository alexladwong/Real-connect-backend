from django.contrib import admin
from django.contrib.auth.admin import UserAdmin as BaseUserAdmin

from apps.accounts.models import (
    ConsentRecord,
    EmailVerification,
    LoginEvent,
    MFADevice,
    PasskeyCredential,
    PasswordReset,
    User,
    UserSession,
)


class ReadOnlyAdmin(admin.ModelAdmin):
    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False


@admin.register(User)
class UserAdmin(BaseUserAdmin):
    ordering = ["-created_at"]
    list_display = ("email", "status", "is_staff_user", "mfa_enabled", "created_at")
    list_filter = ("status", "is_staff_user", "mfa_enabled", "is_adult_confirmed")
    search_fields = ("email", "display_name", "phone")
    readonly_fields = ("password", "created_at", "updated_at")
    fieldsets = (
        (None, {"fields": ("email", "password", "status")}),
        ("Profile", {"fields": ("display_name", "phone", "date_of_birth", "is_adult_confirmed")}),
        ("Security", {"fields": ("email_verified_at", "phone_verified_at", "mfa_enabled", "is_staff_user")}),
        ("Dates", {"fields": ("created_at", "updated_at")}),
    )
    add_fieldsets = (
        (None, {
            "classes": ("wide",),
            "fields": ("email", "password1", "password2", "status"),
        }),
    )


@admin.register(UserSession)
class UserSessionAdmin(admin.ModelAdmin):
    list_display = ("user", "device_label", "is_active", "created_at", "revoked_at")
    list_filter = ("is_active",)
    search_fields = ("user__email", "device_label")
    readonly_fields = ("created_at", "updated_at", "revoked_at")


@admin.register(EmailVerification)
class EmailVerificationAdmin(ReadOnlyAdmin):
    list_display = ("user", "created_at", "expires_at", "consumed_at")
    search_fields = ("user__email",)


@admin.register(PasswordReset)
class PasswordResetAdmin(ReadOnlyAdmin):
    list_display = ("user", "created_at", "expires_at", "consumed_at")
    search_fields = ("user__email",)


@admin.register(MFADevice)
class MFADeviceAdmin(admin.ModelAdmin):
    list_display = ("user", "name", "is_active", "last_used_at", "created_at")
    search_fields = ("user__email",)
    exclude = ("secret",)  # TOTP secrets are never editable via admin

    def has_delete_permission(self, request, obj=None):
        return request.user.is_superuser


@admin.register(PasskeyCredential)
class PasskeyCredentialAdmin(ReadOnlyAdmin):
    list_display = ("user", "name", "sign_count", "last_used_at", "created_at")
    search_fields = ("user__email", "credential_id")


@admin.register(LoginEvent)
class LoginEventAdmin(ReadOnlyAdmin):
    list_display = ("user", "email_attempted", "outcome", "suspicious", "created_at")
    list_filter = ("outcome", "suspicious")
    search_fields = ("user__email", "email_attempted")


@admin.register(ConsentRecord)
class ConsentRecordAdmin(ReadOnlyAdmin):
    list_display = ("user", "purpose", "granted", "policy_version", "created_at")
    list_filter = ("purpose", "granted")
    search_fields = ("user__email",)
