"""Push notification adapters (FCM / APNs). Env-gated; raises when unconfigured."""
import logging

import httpx
from django.conf import settings

logger = logging.getLogger(__name__)


class PushNotConfigured(Exception):
    pass


def send_push(user, title: str, body: str, data: dict | None = None) -> None:
    """Send push to all of a user's registered devices.

    Device tokens are stored per platform; currently resolves tokens from the
    user's push device records (added by mobile clients via /notifications/devices).
    """
    tokens = list(
        user.push_devices.filter(is_active=True).values_list("token", "platform")
    )
    if not tokens:
        return
    for token, platform in tokens:
        try:
            if platform == "android":
                _fcm(token, title, body, data or {})
            elif platform == "ios":
                _apns(token, title, body, data or {})
        except PushNotConfigured:
            logger.info("Push provider not configured; skipping")
            return
        except Exception:
            logger.warning("Push send failed for platform %s", platform, exc_info=True)


def _fcm(token: str, title: str, body: str, data: dict):
    if not settings.FCM_SERVER_KEY:
        raise PushNotConfigured("FCM_SERVER_KEY not set")
    resp = httpx.post(
        "https://fcm.googleapis.com/fcm/send",
        headers={"Authorization": f"key={settings.FCM_SERVER_KEY}"},
        json={
            "to": token,
            "notification": {"title": title, "body": body},
            "data": {k: str(v) for k, v in data.items()},
        },
        timeout=10,
    )
    resp.raise_for_status()


def _apns(token: str, title: str, body: str, data: dict):
    if not (settings.APNS_KEY_ID and settings.APNS_TEAM_ID and settings.APNS_BUNDLE_ID and settings.APNS_PRIVATE_KEY):
        raise PushNotConfigured("APNs credentials not set")
    # APNs requires a provider JWT signed with the .p8 key; implemented when
    # credentials are provisioned. Until then this raises rather than faking.
    raise PushNotConfigured("APNs provider not yet implemented")
