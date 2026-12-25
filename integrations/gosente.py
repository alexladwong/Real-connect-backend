"""GosentePay client — Uganda MTN MoMo / Airtel Money collections & payouts.

API reference: https://gosentepay.com/developers

- ``POST /authorization_token`` exchanges the API key for a ~24h bearer token.
- ``POST /deposit`` sends an STK prompt to the customer (amount is whole UGX).
- ``POST /withdraw`` sends mobile money out of the GosentePay wallet.
- ``POST /transaction-status`` performs a live status check by our ``ref``.

All money amounts accepted by this module are whole UGX. The application stores
them in ``Payment.amount_cents`` multiplied by 100 to match the existing
cent-based payment model and UI formatting.
"""
from __future__ import annotations

import re
import threading
import time
from typing import Any

import httpx
from django.conf import settings

from integrations.payments import PaymentNotConfigured

SUCCESS_STATUSES = {"successful", "success", "completed", "paid"}
FAILED_STATUSES = {"failed", "cancelled", "canceled", "rejected"}
MIN_AMOUNT_UGX = 500

_token_lock = threading.Lock()
_token_cache: dict[str, Any] = {"token": "", "expires_at": 0.0}


class GosenteError(Exception):
    """A provider or transport error with a user-safe message."""

    def __init__(self, message: str, *, status_code: int | None = None, payload: dict | None = None):
        super().__init__(message)
        self.status_code = status_code
        self.payload = payload or {}


def is_configured() -> bool:
    return bool(settings.GOSENTE_API_KEY and settings.GOSENTE_SECRET_KEY)


def _base_url() -> str:
    return (settings.GOSENTE_BASE_URL or "https://api.gosentepay.com/v1").rstrip("/")


def _timeout() -> float:
    return float(getattr(settings, "GOSENTE_TIMEOUT_SECONDS", 30) or 30)


def _error_message(response: httpx.Response) -> str:
    try:
        body = response.json()
    except ValueError:
        body = None
    if isinstance(body, dict):
        for key in ("message", "error", "status"):
            message = body.get(key)
            if isinstance(message, str) and message:
                return message[:300]
    return f"GosentePay returned HTTP {response.status_code}."


def normalize_ug_phone(raw: str) -> str:
    """Return 256XXXXXXXXX from common Ugandan formats (077…, +256…, 7…)."""
    digits = re.sub(r"\D", "", raw or "")
    if digits.startswith("00256"):
        digits = digits[2:]
    if digits.startswith("256"):
        normalized = digits
    elif len(digits) == 10 and digits.startswith("0"):
        normalized = "256" + digits[1:]
    elif len(digits) == 9:
        normalized = "256" + digits
    else:
        normalized = digits
    if len(normalized) != 12 or not normalized.startswith("256"):
        raise GosenteError(
            "Enter a valid Ugandan mobile-money number, for example 0770000000 or 256770000000."
        )
    return normalized


def _invalidate_token() -> None:
    with _token_lock:
        _token_cache["token"] = ""
        _token_cache["expires_at"] = 0.0


def _access_token(*, force: bool = False) -> str:
    if not is_configured():
        raise PaymentNotConfigured("GosentePay is not configured.")
    now = time.time()
    with _token_lock:
        if not force and _token_cache["token"] and _token_cache["expires_at"] - 60 > now:
            return _token_cache["token"]
        try:
            response = httpx.post(
                f"{_base_url()}/authorization_token",
                json={"api_key": settings.GOSENTE_API_KEY},
                timeout=_timeout(),
            )
        except httpx.HTTPError as exc:
            raise GosenteError("Could not reach GosentePay. Please try again.") from exc
        if response.status_code >= 400:
            raise GosenteError(_error_message(response), status_code=response.status_code)
        try:
            data = response.json()
        except ValueError as exc:
            raise GosenteError("GosentePay returned an invalid authorization response.") from exc
        token = data.get("token") if isinstance(data, dict) else None
        if not token:
            raise GosenteError("GosentePay did not return an access token.")
        try:
            expires_in = max(60, int(data.get("expires_in") or 3600))
        except (TypeError, ValueError):
            expires_in = 3600
        _token_cache["token"] = token
        _token_cache["expires_at"] = now + expires_in
        return token


def _request(method: str, path: str, payload: dict | None = None, *, attempt: int = 0) -> dict:
    token = _access_token(force=attempt > 0)
    headers = {"Accept": "application/json", "Authorization": f"Bearer {token}"}
    try:
        response = httpx.request(
            method,
            f"{_base_url()}{path}",
            headers=headers,
            json=payload,
            timeout=_timeout(),
        )
    except httpx.HTTPError as exc:
        raise GosenteError("Could not reach GosentePay. Please try again.") from exc

    if response.status_code == 401 and attempt == 0:
        _invalidate_token()
        return _request(method, path, payload, attempt=1)
    if response.status_code >= 400:
        try:
            body = response.json()
        except ValueError:
            body = None
        raise GosenteError(
            _error_message(response),
            status_code=response.status_code,
            payload=body if isinstance(body, dict) else {},
        )
    try:
        data = response.json()
    except ValueError as exc:
        raise GosenteError("GosentePay returned an invalid response.") from exc
    if not isinstance(data, dict):
        raise GosenteError("GosentePay returned an unexpected response.")
    return data


def request_deposit(*, phone: str, amount_ugx: int, email: str, ref: str, callback: str) -> dict:
    """Send an STK payment prompt to the customer's MTN/Airtel wallet."""
    if int(amount_ugx) < MIN_AMOUNT_UGX:
        raise GosenteError(f"The minimum mobile-money payment is UGX {MIN_AMOUNT_UGX}.")
    data = _request(
        "POST",
        "/deposit",
        {
            "secret_key": settings.GOSENTE_SECRET_KEY,
            "phone": phone,
            "amount": int(amount_ugx),
            "email": email,
            "ref": ref,
            "callback": callback,
            "currency": "UGX",
        },
    )
    if str(data.get("status", "")).lower() != "success":
        raise GosenteError(str(data.get("message") or "GosentePay rejected the payment request."))
    return data


def request_withdrawal(*, phone: str, amount_ugx: int, email: str, reason: str, ref: str) -> dict:
    """Send money from the GosentePay wallet to an MTN/Airtel number."""
    if int(amount_ugx) < MIN_AMOUNT_UGX:
        raise GosenteError(f"The minimum mobile-money withdrawal is UGX {MIN_AMOUNT_UGX}.")
    data = _request(
        "POST",
        "/withdraw",
        {
            "secret_key": settings.GOSENTE_SECRET_KEY,
            "phone": phone,
            "amount": int(amount_ugx),
            "email": email,
            "reason": reason[:200] or "Real Connect payment",
            "ref": ref,
        },
    )
    if str(data.get("status", "")).lower() != "success":
        raise GosenteError(str(data.get("message") or "GosentePay rejected the withdrawal."))
    return data


def transaction_status(ref: str) -> dict:
    """Ask GosentePay for the authoritative status of a deposit/withdrawal."""
    return _request("POST", "/transaction-status", {"ref": ref})


def withdraw_fee(amount_ugx: int) -> dict:
    """Preview the tiered withdrawal fee (read-only)."""
    return _request("GET", f"/withdraw-fee?amount={int(amount_ugx)}")


def classify_transaction(data: dict) -> str:
    """Map GosentePay's transaction_status to succeeded / failed / pending."""
    raw = str(data.get("transaction_status") or "").strip().lower()
    if raw in SUCCESS_STATUSES:
        return "succeeded"
    if raw in FAILED_STATUSES:
        return "failed"
    return "pending"
