"""Neon Auth (Managed Better Auth) JWT verification and explicit account linking.

Neon Auth issues short-lived EdDSA (Ed25519) JWTs. We verify them against the
branch JWKS, then either link the identity to an *already authenticated*
Django account or sign that linked account back in. We deliberately never
match on email alone: Neon Auth does not require email verification by
default, so email matching would let someone claim an existing account.
"""
from __future__ import annotations

from functools import lru_cache
from urllib.parse import urlparse

import jwt
from django.conf import settings
from jwt import PyJWKClient, PyJWKClientError, PyJWTError

from apps.accounts.models import User
from apps.accounts.services import establish_session


class NeonAuthError(Exception):
    def __init__(self, message: str, *, code: str = "invalid_neon_token", status: int = 401):
        super().__init__(message)
        self.code = code
        self.status = status


@lru_cache(maxsize=4)
def _jwks_client(jwks_url: str) -> PyJWKClient:
    return PyJWKClient(jwks_url, cache_keys=True, lifespan=600, timeout=10)


def _origin() -> str:
    parsed = urlparse(settings.NEON_AUTH_BASE_URL)
    if not parsed.scheme or not parsed.netloc:
        raise NeonAuthError(
            "Neon Auth is not configured on the backend.",
            code="neon_auth_not_configured",
            status=503,
        )
    return f"{parsed.scheme}://{parsed.netloc}"


def verify_neon_token(token: str) -> dict:
    """Validate signature, issuer, audience and expiry; return the claims."""
    if not settings.NEON_AUTH_JWKS_URL or not settings.NEON_AUTH_BASE_URL:
        raise NeonAuthError(
            "Neon Auth is not configured on the backend.",
            code="neon_auth_not_configured",
            status=503,
        )
    if not token or token.count(".") != 2:
        raise NeonAuthError("Invalid or expired Neon Auth token.")

    origin = _origin()
    try:
        signing_key = _jwks_client(settings.NEON_AUTH_JWKS_URL).get_signing_key_from_jwt(token)
        claims = jwt.decode(
            token,
            signing_key.key,
            algorithms=["EdDSA"],
            audience=origin,
            issuer=origin,
            options={"require": ["exp", "iat", "iss", "aud", "sub", "email"]},
        )
    except (PyJWKClientError, PyJWTError) as exc:
        raise NeonAuthError("Invalid or expired Neon Auth token.") from exc

    if not claims.get("sub"):
        raise NeonAuthError("Invalid or expired Neon Auth token.")
    return claims


def link_neon_identity(user: User, token: str) -> User:
    """Link a verified Neon Auth identity to an already signed-in account."""
    claims = verify_neon_token(token)
    subject = str(claims["sub"])
    email = str(claims.get("email") or "").strip().lower()
    if email != user.email.lower():
        raise NeonAuthError(
            "The Neon Auth email does not match the signed-in account.",
            code="neon_email_mismatch",
            status=400,
        )

    existing = User.objects.filter(neon_auth_user_id=subject).exclude(pk=user.pk).first()
    if existing is not None:
        raise NeonAuthError(
            "This Neon Auth identity is already linked to another account.",
            code="neon_identity_taken",
            status=409,
        )

    if user.neon_auth_user_id != subject:
        user.neon_auth_user_id = subject
        user.save(update_fields=["neon_auth_user_id"])
    return user


def login_with_neon_identity(token: str, request) -> User | None:
    """Return and sign in the Django user explicitly linked to this identity."""
    claims = verify_neon_token(token)
    user = User.objects.filter(neon_auth_user_id=str(claims["sub"])).first()
    if user is None:
        return None
    if not user.can_authenticate:
        raise NeonAuthError(
            "This account cannot sign in.", code="account_unavailable", status=403
        )
    establish_session(request, user)
    return user
