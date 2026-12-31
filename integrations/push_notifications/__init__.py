"""Push notification adapters (Expo push, Web Push/VAPID, legacy FCM/APNs).

Routing per registered device token:
- platform "web": token is a JSON-encoded PushSubscription -> pywebpush (VAPID)
- Expo push tokens (ExponentPushToken[...] / ExpoPushToken[...]) -> Expo Push API
- other android/ios tokens -> legacy FCM/APNs (env-gated, raises when unconfigured)
"""
import json
import logging

import httpx
from django.conf import settings

logger = logging.getLogger(__name__)

EXPO_PUSH_URL = "https://exp.host/--/api/v1/push/send"


class PushNotConfigured(Exception):
    pass


def send_push(user, title: str, body: str, data: dict | None = None) -> None:
    """Send push to all of a user's registered devices."""
    devices = list(
        user.push_devices.filter(is_active=True).values_list("id", "token", "platform")
    )
    for device_id, token, platform in devices:
        try:
            if platform == "web":
                _web_push(token, title, body, data or {})
            elif _is_expo_token(token):
                _expo_push(token, title, body, data or {})
            elif platform == "android":
                _fcm(token, title, body, data or {})
            elif platform == "ios":
                _apns(token, title, body, data or {})
        except DeviceUnregistered:
            user.push_devices.filter(id=device_id).update(is_active=False)
        except PushNotConfigured:
            logger.info("Push provider not configured; skipping platform %s", platform)
        except Exception:
            logger.warning("Push send failed for platform %s", platform, exc_info=True)


def _is_expo_token(token: str) -> bool:
    return token.startswith("ExponentPushToken[") or token.startswith("ExpoPushToken[")


def _expo_push(token: str, title: str, body: str, data: dict):
    """Send via Expo Push API — works for Android (FCM) and iOS (APNs) without
    holding provider credentials ourselves; Expo manages both."""
    resp = httpx.post(
        EXPO_PUSH_URL,
        json={
            "to": token,
            "title": title,
            "body": body,
            "sound": "default",
            "data": {k: str(v) for k, v in data.items()},
        },
        timeout=10,
    )
    resp.raise_for_status()
    payload = resp.json()
    ticket = (payload.get("data") or [{}])[0]
    if ticket.get("status") == "error":
        details = ticket.get("details") or {}
        # Device unregistered / token invalid — deactivate so we stop retrying.
        if details.get("error") in ("DeviceNotRegistered", "InvalidCredentials"):
            raise DeviceUnregistered(str(ticket.get("message") or "device unregistered"))
        raise RuntimeError(str(ticket.get("message") or "expo push error"))


class DeviceUnregistered(Exception):
    pass


def _web_push(token: str, title: str, body: str, data: dict):
    """Send a Web Push message. `token` holds the JSON PushSubscription."""
    if not (settings.VAPID_PUBLIC_KEY and settings.VAPID_PRIVATE_KEY):
        raise PushNotConfigured("VAPID keys not set")
    try:
        subscription_info = json.loads(token)
    except (TypeError, ValueError) as exc:
        raise ValueError("web push token is not a valid subscription JSON") from exc

    conv_id = data.get("conversation_id")
    target = f"/app/messages/{conv_id}" if conv_id else (data.get("url") or "/app")

    from pywebpush import WebPushException, webpush

    try:
        webpush(
            subscription_info=subscription_info,
            data=json.dumps({
                "title": title,
                "body": body,
                "data": {k: str(v) for k, v in data.items()},
                "url": target,
            }),
            vapid_private_key=settings.VAPID_PRIVATE_KEY,
            vapid_claims={"sub": settings.VAPID_SUBJECT},
            ttl=3600,
        )
    except WebPushException as exc:
        status_code = getattr(getattr(exc, "response", None), "status_code", None)
        if status_code in (404, 410):
            raise DeviceUnregistered("subscription expired") from exc
        raise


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
    raise PushNotConfigured("APNs provider not yet implemented")
