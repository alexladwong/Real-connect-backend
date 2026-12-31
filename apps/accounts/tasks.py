"""Celery tasks for account emails."""
from urllib.parse import urlencode

from celery import shared_task
from django.conf import settings

from apps.common.emailing import send_branded_email


@shared_task(bind=True, max_retries=3, default_retry_delay=60)
def send_verification_email(self, user_id: str, token: str, next_path: str = ""):
    from apps.accounts.models import User

    user = User.objects.filter(id=user_id).first()
    if not user:
        return
    query = {"token": token}
    if next_path:
        query["next"] = next_path
    url = f"{settings.FRONTEND_URL}/verify-email?{urlencode(query)}"
    send_branded_email(
        to=user.email,
        subject="Verify your Real-Connect email",
        title="Welcome to Real Connect",
        eyebrow="Verify your email",
        paragraphs=[
            "Thanks for joining Real Connect — a more meaningful way to meet people.",
            "Please confirm your email address to secure your account and start discovering connections.",
        ],
        cta_label="Verify email address",
        cta_url=url,
        footer_note="This verification link expires in 24 hours. If you didn't create a Real Connect account, you can ignore this email.",
        preheader="Confirm your email to activate your Real Connect account.",
    )


@shared_task(bind=True, max_retries=3, default_retry_delay=60)
def send_password_reset_email(self, user_id: str, token: str):
    from apps.accounts.models import User

    user = User.objects.filter(id=user_id).first()
    if not user:
        return
    url = f"{settings.FRONTEND_URL}/reset-password?token={token}"
    send_branded_email(
        to=user.email,
        subject="Reset your Real-Connect password",
        title="Reset your password",
        eyebrow="Account security",
        paragraphs=[
            "We received a request to reset the password for your Real Connect account.",
            "Choose a new password using the button below. For your security, this link expires in 1 hour.",
        ],
        cta_label="Reset password",
        cta_url=url,
        footer_note="If you did not request a password reset, you can ignore this email — your password will stay the same.",
        preheader="Reset your Real Connect password.",
    )


@shared_task(bind=True, max_retries=3, default_retry_delay=60)
def send_security_notification(self, user_id: str, subject: str, message: str):
    from apps.accounts.models import User

    user = User.objects.filter(id=user_id).first()
    if not user:
        return
    send_branded_email(
        to=user.email,
        subject=subject,
        title=subject,
        eyebrow="Security alert",
        paragraphs=[message],
        cta_url=f"{settings.FRONTEND_URL}/app/account",
        footer_note="This is an automated security notification from Real Connect. If this wasn't you, change your password immediately and contact support.",
        preheader=message[:140],
    )
