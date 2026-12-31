"""Auth endpoint routes."""
from django.urls import path

from apps.accounts import views

urlpatterns = [
    path("register/", views.RegisterView.as_view(), name="auth-register"),
    path("login/", views.LoginView.as_view(), name="auth-login"),
    path("google/config/", views.GoogleAuthConfigView.as_view(), name="auth-google-config"),
    path("google/", views.GoogleLoginView.as_view(), name="auth-google"),
    path("neon/login/", views.NeonAuthLoginView.as_view(), name="auth-neon-login"),
    path("neon/link/", views.NeonAuthLinkView.as_view(), name="auth-neon-link"),
    path("logout/", views.LogoutView.as_view(), name="auth-logout"),
    path("me/", views.MeView.as_view(), name="auth-me"),
    path("ws-token/", views.WsTokenView.as_view(), name="auth-ws-token"),
    path("email/verify/", views.VerifyEmailView.as_view(), name="auth-email-verify"),
    path("email/resend/", views.ResendVerificationView.as_view(), name="auth-email-resend"),
    path("password/reset/", views.PasswordResetRequestView.as_view(), name="auth-password-reset"),
    path("password/reset/confirm/", views.PasswordResetConfirmView.as_view(), name="auth-password-reset-confirm"),
    path("password/change/", views.PasswordChangeView.as_view(), name="auth-password-change"),
    path("mfa/verify/", views.MFAVerifyView.as_view(), name="auth-mfa-verify"),
    path("mfa/setup/", views.MFASetupView.as_view(), name="auth-mfa-setup"),
    path("mfa/enable/", views.MFAEnableView.as_view(), name="auth-mfa-enable"),
    path("mfa/disable/", views.MFADisableView.as_view(), name="auth-mfa-disable"),
    path("mfa/staff-setup/", views.StaffMFASetupView.as_view(), name="auth-mfa-staff-setup"),
    path("mfa/staff-enable/", views.StaffMFAEnableView.as_view(), name="auth-mfa-staff-enable"),
    path("passkeys/", views.PasskeyListView.as_view(), name="passkey-list"),
    path("passkeys/<uuid:passkey_id>/", views.PasskeyListView.as_view(), name="passkey-delete"),
    path("passkeys/register/options/", views.PasskeyRegisterOptionsView.as_view(), name="passkey-register-options"),
    path("passkeys/register/verify/", views.PasskeyRegisterVerifyView.as_view(), name="passkey-register-verify"),
    path("passkeys/authenticate/options/", views.PasskeyAuthOptionsView.as_view(), name="passkey-auth-options"),
    path("passkeys/authenticate/verify/", views.PasskeyAuthVerifyView.as_view(), name="passkey-auth-verify"),
]
