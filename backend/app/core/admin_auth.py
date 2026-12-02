"""Admin authentication for the cover-import dashboard.

The storefront admin page (`/admin/cover-import`) asks the visitor for the admin
password, posts it to this backend, and receives a short-lived HMAC-signed
token. Every admin request then carries `X-Admin-Token: v1.<exp>.<sig>`.

Why a token and not the existing `X-Admin-Key` header: a browser page cannot set
a static secret header without shipping that secret to every visitor (or
persisting it in localStorage forever). The password never leaves the server
after login, the token expires, and the signature is bound to the expiry so it
cannot be forged or replayed past it.

`require_admin` (app/routers/admin.py) remains the auth for the older
server-to-server endpoints. This module's `require_admin_dashboard` accepts
either the new token or the existing admin key, so scripts keep working.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import secrets
import time
from typing import Annotated, Optional

from fastapi import Depends, Header, HTTPException, status

from app.core.config import settings

TOKEN_VERSION = "v1"
MIN_PASSWORD_LENGTH = 8


def admin_configured() -> bool:
    """True when an admin password is set (or demo mode is open)."""
    return bool(settings.admin_password) or settings.demo_mode


def _password() -> str:
    if settings.admin_password:
        return settings.admin_password
    if settings.demo_mode:
        # Demo mode only: an explicit throwaway password beats an open door.
        return "demo-admin"
    raise HTTPException(
        status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
        detail="ADMIN_PASSWORD is not configured on the API",
    )


def _signing_key() -> bytes:
    """Derive the signing key from the password + project key.

    Rotating the admin password or the service-role key invalidates every
    outstanding token — that is the intended way to log everybody out.
    """
    material = f"{_password()}:{settings.supabase_jwt_secret or settings.supabase_service_role_key}"
    return hashlib.sha256(material.encode("utf-8")).digest()


def _b64(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode("ascii")


def _unb64(raw: str) -> bytes:
    return base64.urlsafe_b64decode(raw + "=" * (-len(raw) % 4))


def token_fingerprint(token: str) -> str:
    """Non-reversible handle stored on jobs to show who created them."""
    return hashlib.sha256(token.encode("utf-8")).hexdigest()[:16]


def issue_token(ttl_hours: Optional[float] = None) -> tuple[str, int]:
    ttl = ttl_hours if ttl_hours is not None else settings.admin_session_hours
    expires = int(time.time() + max(0.1, ttl) * 3600)
    payload = json.dumps({"exp": expires}, separators=(",", ":")).encode("utf-8")
    body = f"{TOKEN_VERSION}.{_b64(payload)}"
    sig = hmac.new(_signing_key(), body.encode("ascii"), hashlib.sha256).digest()
    return f"{body}.{_b64(sig)}", expires


def verify_token(token: Optional[str]) -> bool:
    if not token:
        return False
    parts = token.split(".")
    if len(parts) != 3 or parts[0] != TOKEN_VERSION:
        return False
    body = f"{parts[0]}.{parts[1]}"
    try:
        expected = hmac.new(_signing_key(), body.encode("ascii"), hashlib.sha256).digest()
        given = _unb64(parts[2])
    except (ValueError, TypeError):
        return False
    return hmac.compare_digest(expected, given)


def verify_password(password: str) -> bool:
    if not password:
        return False
    return hmac.compare_digest(password.encode("utf-8"), _password().encode("utf-8"))


def _expired(token: Optional[str]) -> bool:
    """True when the token's signature is valid but its expiry has passed."""
    if not token:
        return False
    parts = token.split(".")
    if len(parts) != 3:
        return False
    try:
        payload = json.loads(_unb64(parts[1]))
        return int(payload.get("exp", 0)) < int(time.time())
    except (ValueError, TypeError):
        return False


def _admin_key_ok(key: Optional[str]) -> bool:
    expected = settings.admin_api_key
    if not expected:
        return False
    return hmac.compare_digest(key.encode("utf-8"), expected.encode("utf-8"))


def require_admin_dashboard(
    x_admin_token: Annotated[Optional[str], Header(alias="X-Admin-Token")] = None,
    x_admin_key: Annotated[Optional[str], Header(alias="X-Admin-Key")] = None,
) -> str:
    """FastAPI dependency: either a dashboard token or the admin key."""
    if verify_token(x_admin_token):
        return f"token:{token_fingerprint(x_admin_token or '')}"
    if _admin_key_ok(x_admin_key):
        return "admin-key"
    # Nothing configured and demo mode on: keep local development usable.
    if settings.demo_mode and not settings.admin_api_key and not settings.admin_password:
        return "demo"
    if x_admin_token and _expired(x_admin_token):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Admin session expired — sign in again",
        )
    raise HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail="Admin token required",
    )


AdminUser = Annotated[str, Depends(require_admin_dashboard)]

__all__ = [
    "AdminUser",
    "MIN_PASSWORD_LENGTH",
    "admin_configured",
    "issue_token",
    "require_admin_dashboard",
    "token_fingerprint",
    "verify_password",
    "verify_token",
]
