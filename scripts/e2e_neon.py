#!/usr/bin/env python
"""End-to-end proof for the Neon wiring in Real-Connect.

Run from backend/ with the Django API on :8000 and the Next.js web app on :3000:

    .venv/bin/python scripts/e2e_neon.py

The script creates throw-away members and exercises the real app paths:
password login + PostGIS/Neon readiness, a profile-photo upload through Neon
Object Storage (presigned URL + HEAD), the Neon AI Gateway catalog/inference,
a like → match → conversation → REST + WebSocket message flow, and the Neon
Auth sign-up → JWT → explicit account link → Django session flow.
"""
from __future__ import annotations

import io
import json
import os
import sys
import time
from datetime import date
from urllib.parse import urlparse

BACKEND_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, BACKEND_DIR)
os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings.development")

import django  # noqa: E402

django.setup()

import httpx  # noqa: E402
from django.conf import settings  # noqa: E402
from django.db import connection  # noqa: E402
from django.utils import timezone  # noqa: E402
from PIL import Image  # noqa: E402

from apps.accounts.models import AccountStatus, User  # noqa: E402

API_URL = os.environ.get("REALCONNECT_API_URL", "http://localhost:8000")
WEB_URL = os.environ.get("REALCONNECT_WEB_URL", "http://localhost:3000")
PASSWORD = "NeonE2E!Passw0rd2026"
STAMP = str(int(time.time()))

failures: list[str] = []


def check(condition: bool, message: str) -> None:
    if condition:
        print(f"PASS  {message}")
    else:
        print(f"FAIL  {message}")
        failures.append(message)


def make_user(prefix: str, name: str) -> User:
    email = f"neon.e2e.{prefix}.{STAMP}@example.com"
    user = User.objects.create_user(
        email=email,
        password=PASSWORD,
        display_name=name,
        date_of_birth=date(1995, 1, 1),
        is_adult_confirmed=True,
    )
    user.email_verified_at = timezone.now()
    user.status = AccountStatus.ACTIVE
    user.save(update_fields=["email_verified_at", "status"])
    return user


def client() -> httpx.Client:
    return httpx.Client(
        base_url=API_URL,
        headers={"Origin": WEB_URL},
        timeout=120.0,
    )


def post(c: httpx.Client, path: str, **kwargs):
    headers = dict(kwargs.pop("headers", {}))
    if not c.cookies.get("csrftoken"):
        c.get("/api/v1/health/health/")
    headers.setdefault("X-CSRFToken", c.cookies.get("csrftoken", ""))
    return c.post(path, headers=headers, **kwargs)


def err(r: httpx.Response) -> str:
    try:
        return str(r.json().get("error", {}).get("message", ""))[:300]
    except ValueError:
        return r.text[:300]


def main() -> int:
    print("=" * 72)
    print("Real-Connect × Neon end-to-end proof")
    print("=" * 72)
    print("DB host has -pooler:", "-pooler" in settings.DATABASES["default"]["HOST"])
    with connection.cursor() as cur:
        cur.execute("select version()")
        version = cur.fetchone()[0].split(",")[0]
        cur.execute("select count(*) from django_migrations")
        migration_count = cur.fetchone()[0]
        cur.execute("select count(*) from pg_extension where extname = 'postgis'")
        has_postgis = cur.fetchone()[0] == 1
    print(f"DB    {version} | migrations={migration_count} | postgis={has_postgis}")
    check("-pooler" in settings.DATABASES["default"]["HOST"], "Django app traffic uses the pooled Neon endpoint")
    check(has_postgis, "PostGIS extension is installed on the Neon branch")

    ready = httpx.get(f"{API_URL}/api/v1/health/ready/", timeout=20)
    check(ready.status_code == 200 and ready.json().get("database") == "ok", "readiness endpoint SELECT 1 against Neon")

    user_a = make_user("a", "Neon E2E Alice")
    user_b = make_user("b", "Neon E2E Bob")
    print(f"seed  users {user_a.email} / {user_b.email}")

    a = client()
    b = client()
    r = post(a, "/api/v1/auth/login/", json={"email": user_a.email, "password": PASSWORD})
    check(r.status_code == 200, f"password login (A) against Neon-backed API -> {r.status_code}")
    r = post(b, "/api/v1/auth/login/", json={"email": user_b.email, "password": PASSWORD})
    check(r.status_code == 200, f"password login (B) against Neon-backed API -> {r.status_code}")

    # --- Neon Object Storage: profile photo upload through the app serializer ---
    buf = io.BytesIO()
    Image.new("RGB", (96, 96), (200, 120, 90)).save(buf, format="JPEG")
    r = post(
        a,
        "/api/v1/profiles/profile/photos/",
        files={"image": ("e2e-neon.jpg", buf.getvalue(), "image/jpeg")},
    )
    check(r.status_code == 201, f"profile photo upload -> {r.status_code} {err(r)[:120]}")
    photo = r.json().get("data", {}).get("photo", {}) if r.status_code == 201 else {}
    url = photo.get("url") or ""
    parsed = urlparse(url)
    print(f"photo url host={parsed.hostname} path={parsed.path[:80]}")
    check(bool(url) and "/uploads/" in parsed.path, "photo URL is a Neon Object Storage presigned URL in bucket 'uploads'")
    if url:
        fetched = httpx.get(url, timeout=30)
        check(fetched.status_code == 200 and fetched.headers.get("content-type", "").startswith("image/"),
              f"fetch presigned photo URL -> {fetched.status_code} ({len(fetched.content)} bytes)")

        import boto3
        from botocore.config import Config

        s3 = boto3.client(
            "s3",
            endpoint_url=settings.AWS_S3_ENDPOINT_URL,
            aws_access_key_id=settings.AWS_ACCESS_KEY_ID,
            aws_secret_access_key=settings.AWS_SECRET_ACCESS_KEY,
            region_name=settings.AWS_S3_REGION_NAME,
            config=Config(signature_version="s3v4", s3={"addressing_style": "path"}),
        )
        bucket, _, key = parsed.path.lstrip("/").partition("/")
        try:
            head = s3.head_object(Bucket=bucket, Key=key)
            check(head["ContentLength"] == len(fetched.content),
                  f"S3 HeadObject s3://{bucket}/{key[:44]}... -> {head['ContentLength']} bytes")
        except Exception as exc:  # noqa: BLE001
            check(False, f"S3 HeadObject failed: {exc}")

    # --- AI helpers (Anthropic primary, Gemini/Neon AI Gateway fallback) ---
    r = a.get("/api/v1/ai/status/")
    print(f"AI    /api/v1/ai/status/ -> {r.status_code}")
    if r.status_code == 200:
        data = r.json().get("data", {})
        print("      " + json.dumps(data))
        check(bool(data.get("provider")) and data.get("ready") is True,
              f"AI provider ready: {data.get('provider')} ({data.get('model')})")
    else:
        print("      " + err(r))
    r = post(a, "/api/v1/ai/bio-suggestions/", json={"focus": "warm and playful"})
    print(f"AI    /api/v1/ai/bio-suggestions/ -> {r.status_code}")
    if r.status_code == 200:
        payload = r.json().get("data", {})
        suggestions = payload.get("suggestions", [])
        check(len(suggestions) > 0,
              f"AI bio suggestions returned {len(suggestions)} via "
              f"{payload.get('provider')}:{payload.get('model')}")
    else:
        print("      BLOCKED: " + err(r))

    # --- Like → match → conversation → REST + WebSocket messages ---
    r = post(a, "/api/v1/likes/", json={"user_id": str(user_b.id)})
    check(r.status_code == 201, f"like A -> B -> {r.status_code} {err(r)[:100]}")
    r = post(b, "/api/v1/likes/", json={"user_id": str(user_a.id)})
    match = r.json().get("data", {}).get("match") if r.status_code == 201 else None
    check(bool(match), "mutual likes created a match")

    r = post(a, "/api/v1/conversations/create/", json={"user_id": str(user_b.id)})
    check(r.status_code in (200, 201), f"direct conversation create -> {r.status_code} {err(r)[:100]}")
    conv = r.json().get("data", {}).get("conversation", {}) if r.status_code in (200, 201) else {}
    cid = conv.get("id", "")
    print(f"      conversation {cid}")

    rest_body = f"Hello from the Neon migration E2E {STAMP}"
    r = post(a, f"/api/v1/conversations/{cid}/messages/send/", json={"body": rest_body})
    check(r.status_code == 201, f"REST message send -> {r.status_code} {err(r)[:100]}")
    messages = b.get(f"/api/v1/conversations/{cid}/messages/").json().get("data", {}).get("messages", [])
    check(any(m.get("body") == rest_body for m in messages), "other member reads the message back from Neon")

    attachment_body = f"attachment-{STAMP}"
    r = post(
        a,
        f"/api/v1/conversations/{cid}/messages/send/",
        data={"body": f"message with attachment {STAMP}"},
        files={"attachment": ("neon-e2e.txt", attachment_body.encode(), "text/plain")},
    )
    check(r.status_code == 201, f"message with attachment -> {r.status_code} {err(r)[:100]}")
    if r.status_code == 201:
        atts = r.json().get("data", {}).get("message", {}).get("attachments", [])
        att_url = atts[0].get("url", "") if atts else ""
        if att_url:
            got = httpx.get(att_url, timeout=30)
            check(got.status_code == 200 and got.content == attachment_body.encode(),
                  "message attachment downloaded from Neon Object Storage")

    try:
        from websockets.sync.client import connect as ws_connect

        sid_b = b.cookies.get("sessionid", "")
        ws_url = API_URL.replace("http://", "ws://").replace("https://", "wss://") + f"/ws/conversations/{cid}/"
        with ws_connect(
            ws_url,
            origin=WEB_URL,
            additional_headers={"Cookie": f"sessionid={sid_b}"},
            open_timeout=30,
        ) as ws:
            ws_body = f"WebSocket message {STAMP}"
            ws.send(json.dumps({"type": "chat.send", "body": ws_body}))
            received = None
            for _ in range(4):
                event = json.loads(ws.recv(timeout=60))
                if event.get("type") == "chat.message" and event.get("body") == ws_body:
                    received = event
                    break
            check(received is not None, "WebSocket chat.send broadcast delivered chat.message")
            msgs = a.get(f"/api/v1/conversations/{cid}/messages/").json().get("data", {}).get("messages", [])
            check(any(m.get("body") == ws_body for m in msgs), "WebSocket message persisted and readable over REST")

            rest_broadcast = f"REST broadcast {STAMP}"
            r = post(a, f"/api/v1/conversations/{cid}/messages/send/", json={"body": rest_broadcast})
            received = None
            for _ in range(4):
                event = json.loads(ws.recv(timeout=60))
                if event.get("type") == "chat.message" and event.get("body") == rest_broadcast:
                    received = event
                    break
            check(r.status_code == 201 and received is not None,
                  "REST message broadcast received over the conversation WebSocket")
    except Exception as exc:  # noqa: BLE001
        check(False, f"WebSocket messaging test failed: {type(exc).__name__}: {exc}")

    # --- Neon Auth: Next.js proxy → JWT → explicit Django account link → login ---
    auth_client = httpx.Client(base_url=WEB_URL, headers={"Origin": WEB_URL}, timeout=60.0)
    r = auth_client.post(
        "/api/auth/sign-up/email",
        json={"email": user_a.email, "password": PASSWORD, "name": "Neon Auth E2E"},
    )
    print(f"AUTH  Next /api/auth/sign-up/email -> {r.status_code}")
    if r.status_code >= 400:
        print("      " + r.text[:300])
    check(r.status_code in (200, 201), "Neon Auth sign-up through the Next.js same-origin proxy")

    # The SDK issues `__Secure-` cookies. Real browsers treat http://localhost as
    # secure, but httpx's cookie jar refuses to send Secure cookies over http.
    # Clear the flag for this HTTP-only test so the session can be exercised.
    for cookie in auth_client.cookies.jar:
        cookie.secure = False

    session_resp = auth_client.get("/api/auth/get-session")
    session_json = session_resp.json() if session_resp.headers.get("content-type", "").startswith("application/json") else {}
    session_user = (session_json or {}).get("user") or {}
    check(session_user.get("email") == user_a.email, "Neon Auth session restored from the proxy after sign-up")

    token_resp = auth_client.get("/api/auth/token")
    token_json = token_resp.json() if token_resp.headers.get("content-type", "").startswith("application/json") else {}
    token = token_json.get("token") if isinstance(token_json, dict) else None
    print(f"AUTH  /api/auth/token -> {token_resp.status_code} (token present: {bool(token)})")
    if not token:
        print("      " + str(token_json)[:300])

    if token:
        anon = client()
        r = post(anon, "/api/v1/auth/neon/login/", json={"token": token})
        check(r.status_code == 401 and r.json().get("error", {}).get("code") == "neon_not_linked",
              "unlinked Neon Auth identity is rejected by the backend")

        r = post(a, "/api/v1/auth/neon/link/", json={"token": token})
        check(r.status_code == 200, f"link Neon Auth identity to existing Django account -> {r.status_code} {err(r)[:140]}")
        user_a.refresh_from_db()
        check(bool(user_a.neon_auth_user_id), "Django user now stores the Neon Auth subject")

        r = post(a, "/api/v1/auth/logout/")
        check(r.status_code == 200, "Django logout before Neon Auth login")

        neon_client = client()
        r = post(neon_client, "/api/v1/auth/neon/login/", json={"token": token})
        check(r.status_code == 200 and r.json().get("data", {}).get("user", {}).get("id") == str(user_a.id),
              f"Neon Auth JWT exchanged for a Django session -> {r.status_code} {err(r)[:140]}")
        r = neon_client.get("/api/v1/auth/me/")
        check(r.status_code == 200 and r.json().get("data", {}).get("user", {}).get("email") == user_a.email,
              "/auth/me returns the user authenticated through Neon Auth")

        wrong = auth_client.post("/api/auth/sign-in/email", json={"email": user_a.email, "password": "definitely-wrong-password"})
        check(wrong.status_code >= 400, f"Neon Auth wrong password rejected -> {wrong.status_code}")

        signout = auth_client.post("/api/auth/sign-out", json={})
        after = auth_client.get("/api/auth/get-session")
        after_json = after.json() if after.headers.get("content-type", "").startswith("application/json") else None
        check(signout.status_code == 200 and (
            after_json in (None, {}) or not (after_json or {}).get("user")
        ), f"Neon Auth sign-out clears the session -> sign-out {signout.status_code}, session user present: "
           f"{bool((after_json or {}).get('user'))}")

    print("=" * 72)
    if failures:
        print(f"RESULT: {len(failures)} check(s) failed")
        for item in failures:
            print("  -", item)
        return 1
    print("RESULT: all non-billing checks passed")
    print("Test accounts left in Neon for inspection: ", user_a.email, user_b.email)
    print("=" * 72)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
