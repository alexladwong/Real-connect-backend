"""Celery tasks for account emails."""
from urllib.parse import urlencode

from celery import shared_task
from django.conf import settings
from django.core.mail import send_mail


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
    send_mail(
        subject="Verify your Real-Connect email",
        message=f"Welcome! Confirm your email address:\n\n{url}\n\nThis link expires in 24 hours.",
        from_email=settings.DEFAULT_FROM_EMAIL,
        recipient_list=[user.email],
        fail_silently=False,
    )


@shared_task(bind=True, max_retries=3, default_retry_delay=60)
def send_password_reset_email(self, user_id: str, token: str):
    from apps.accounts.models import User

    user = User.objects.filter(id=user_id).first()
    if not user:
        return
    url = f"{settings.FRONTEND_URL}/reset-password?token={token}"
    send_mail(
        subject="Reset your Real-Connect password",
        message=f"A password reset was requested for your account.\n\n{url}\n\nThis link expires in 1 hour. If you did not request this, ignore this email.",
        from_email=settings.DEFAULT_FROM_EMAIL,
        recipient_list=[user.email],
        fail_silently=False,
    )


@shared_task(bind=True, max_retries=3, default_retry_delay=60)
def send_security_notification(self, user_id: str, subject: str, message: str):
    from apps.accounts.models import User

    user = User.objects.filter(id=user_id).first()
    if not user:
        return
    send_mail(
        subject=subject,
        message=message,
        from_email=settings.DEFAULT_FROM_EMAIL,
        recipient_list=[user.email],
        fail_silently=False,
    )
