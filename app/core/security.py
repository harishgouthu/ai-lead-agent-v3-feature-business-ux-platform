# from __future__ import annotations
#
# import asyncio
# import hashlib
# import hmac as hmac_lib
# import secrets
# from datetime import datetime, timedelta, timezone
# from typing import Any
#
# import bcrypt
# from jose import JWTError, jwt
#
# from app.core.config import get_settings
#
# _PASSWORD_PREFIX = "bcrypt_sha256$"
#
#
# def _prehash_password(password: str) -> bytes:
#     return hashlib.sha256(password.encode("utf-8")).hexdigest().encode("utf-8")
#
#
# def _legacy_truncated_password(password: str) -> bytes:
#     password_bytes = password.encode("utf-8")[:72]
#     return password_bytes.decode("utf-8", errors="ignore").encode("utf-8")
#
#
# # ── password hashing ─────────────────────────────────────────────────────────
# def hash_password(password: str) -> str:
#     """Hash password safely while remaining compatible with existing bcrypt data."""
#     hashed = bcrypt.hashpw(_prehash_password(password), bcrypt.gensalt())
#     return f"{_PASSWORD_PREFIX}{hashed.decode('utf-8')}"
#
#
# def verify_password(plain_password: str, hashed_password: str) -> bool:
#     """Verify password for new pre-hashed format and legacy bcrypt-truncated format."""
#     if hashed_password.startswith(_PASSWORD_PREFIX):
#         stored = hashed_password.removeprefix(_PASSWORD_PREFIX).encode("utf-8")
#         return bcrypt.checkpw(_prehash_password(plain_password), stored)
#
#     # legacy compatibility (old passlib+bcrypt behavior)
#     return bcrypt.checkpw(_legacy_truncated_password(plain_password), hashed_password.encode("utf-8"))
#
#
# # ── API key hashing (SHA-256) ─────────────────────────────────────────────────
# def hash_api_key(api_key: str) -> str:
#     """
#     Hash API key using SHA-256.
#     Raw key shown once — only hash stored in DB.
#     """
#     return hashlib.sha256(api_key.encode()).hexdigest()
#
#
# def verify_api_key(api_key: str, api_key_hash: str) -> bool:
#     """Verify API key using constant-time comparison."""
#     return hmac_lib.compare_digest(hash_api_key(api_key), api_key_hash)
#
#
# # ── JWT tokens ────────────────────────────────────────────────────────────────
# def create_token(subject: str, expires_delta: timedelta, token_type: str) -> str:
#     """Create a signed JWT token with standard temporal/security claims."""
#     if token_type not in {"access", "refresh", "chat"}:
#         raise ValueError("Unsupported token type")
#     if not subject:
#         raise ValueError("Token subject must not be empty")
#
#     settings = get_settings()
#     now = datetime.now(timezone.utc)
#     expire = now + expires_delta
#     payload: dict[str, Any] = {
#         "sub": subject,
#         "type": token_type,
#         "iat": now,
#         "nbf": now,
#         "exp": expire,
#         "jti": secrets.token_urlsafe(16),
#     }
#     return jwt.encode(payload, settings.secret_key, algorithm=settings.algorithm)
#
#
# def create_access_token(subject: str) -> str:
#     """Create short-lived access token."""
#     settings = get_settings()
#     return create_token(
#         subject,
#         timedelta(minutes=settings.access_token_expire_minutes),
#         "access",
#     )
#
#
# def create_refresh_token(subject: str) -> str:
#     """Create long-lived refresh token."""
#     settings = get_settings()
#     return create_token(
#         subject,
#         timedelta(days=settings.refresh_token_expire_days),
#         "refresh",
#     )
#
#
# def create_chat_token(client_id: str, session_external_id: str | None = None) -> str:
#     """Create short-lived token for public chat clients without exposing tenant API key."""
#     if not client_id:
#         raise ValueError("Client id must not be empty")
#
#     settings = get_settings()
#     now = datetime.now(timezone.utc)
#     expire = now + timedelta(minutes=settings.chat_token_expire_minutes)
#     payload: dict[str, Any] = {
#         "sub": client_id,
#         "type": "chat",
#         "iat": now,
#         "nbf": now,
#         "exp": expire,
#         "jti": secrets.token_urlsafe(16),
#     }
#     if session_external_id:
#         payload["sid"] = session_external_id
#
#     return jwt.encode(payload, settings.secret_key, algorithm=settings.algorithm)
#
#
# def decode_token(token: str) -> dict[str, Any]:
#     """Decode and validate JWT token."""
#     settings = get_settings()
#     try:
#         return jwt.decode(
#             token,
#             settings.secret_key,
#             algorithms=[settings.algorithm],
#             options={"verify_aud": False},
#         )
#     except JWTError as exc:
#         raise ValueError("Invalid token") from exc
#
#
# # ── WhatsApp HMAC verification ────────────────────────────────────────────────
# def verify_hmac_signature(payload: bytes, signature: str, secret: str) -> bool:
#     """
#     Verify Meta WhatsApp webhook HMAC-SHA256 signature.
#     Signature header format: sha256=<hex_digest>
#     """
#     if not signature or not signature.startswith("sha256="):
#         return False
#
#     expected = hmac_lib.new(
#         secret.encode(),
#         payload,
#         hashlib.sha256,
#     ).hexdigest()
#     provided = signature.removeprefix("sha256=")
#     return hmac_lib.compare_digest(expected, provided)
#
#
# async def hash_password_async(password: str) -> str:
#     """Async wrapper to avoid blocking event loop during bcrypt hashing."""
#     return await asyncio.to_thread(hash_password, password)
#
#
# async def verify_password_async(plain_password: str, hashed_password: str) -> bool:
#     """Async wrapper to avoid blocking event loop during bcrypt verification."""
#     return await asyncio.to_thread(verify_password, plain_password, hashed_password)



from __future__ import annotations

import asyncio
import hashlib
import hmac as hmac_lib
import secrets
from datetime import datetime, timedelta, timezone
from typing import Any

import bcrypt
from jose import JWTError, jwt

from app.core.config import get_settings

_PASSWORD_PREFIX = "bcrypt_sha256$"


def _prehash_password(password: str) -> bytes:
    return hashlib.sha256(password.encode("utf-8")).hexdigest().encode("utf-8")


def _legacy_truncated_password(password: str) -> bytes:
    password_bytes = password.encode("utf-8")[:72]
    return password_bytes.decode("utf-8", errors="ignore").encode("utf-8")


# ── password hashing ──────────────────────────────────────────────────────────

def hash_password(password: str) -> str:
    """Hash password safely while remaining compatible with existing bcrypt data."""
    hashed = bcrypt.hashpw(_prehash_password(password), bcrypt.gensalt())
    return f"{_PASSWORD_PREFIX}{hashed.decode('utf-8')}"


def verify_password(plain_password: str, hashed_password: str) -> bool:
    """Verify password for new pre-hashed format and legacy bcrypt-truncated format."""
    if hashed_password.startswith(_PASSWORD_PREFIX):
        stored = hashed_password.removeprefix(_PASSWORD_PREFIX).encode("utf-8")
        return bcrypt.checkpw(_prehash_password(plain_password), stored)

    # legacy compatibility (old passlib+bcrypt behavior)
    return bcrypt.checkpw(
        _legacy_truncated_password(plain_password),
        hashed_password.encode("utf-8"),
    )


# ── API key hashing (SHA-256) ─────────────────────────────────────────────────

def hash_api_key(api_key: str) -> str:
    """Hash API key using SHA-256. Raw key shown once — only hash stored in DB."""
    return hashlib.sha256(api_key.encode()).hexdigest()


def verify_api_key(api_key: str, api_key_hash: str) -> bool:
    """Verify API key using constant-time comparison."""
    return hmac_lib.compare_digest(hash_api_key(api_key), api_key_hash)


# ── JWT tokens ────────────────────────────────────────────────────────────────

# All valid token types in the system
_VALID_TOKEN_TYPES = {"access", "refresh", "chat", "invite"}


def create_token(subject: str, expires_delta: timedelta, token_type: str, extra_claims: dict[str, Any] | None = None) -> str:
    """
    Create a signed JWT token with standard temporal/security claims.

    Args:
        subject:       JWT 'sub' — user_id for user tokens, client_id for chat tokens
        expires_delta: How long until the token expires
        token_type:    One of: access | refresh | chat | invite
        extra_claims:  Optional additional payload fields (e.g. client_id for invite)
    """
    if token_type not in _VALID_TOKEN_TYPES:
        raise ValueError(f"Unsupported token type: {token_type!r}. Must be one of {_VALID_TOKEN_TYPES}")
    if not subject:
        raise ValueError("Token subject must not be empty")

    settings = get_settings()
    now = datetime.now(timezone.utc)
    expire = now + expires_delta
    payload: dict[str, Any] = {
        "sub": subject,
        "type": token_type,
        "iat": now,
        "nbf": now,
        "exp": expire,
        "jti": secrets.token_urlsafe(16),
    }
    if extra_claims:
        payload.update(extra_claims)

    return jwt.encode(payload, settings.secret_key, algorithm=settings.algorithm)


def create_access_token(subject: str) -> str:
    """Create short-lived access token for API requests."""
    settings = get_settings()
    return create_token(
        subject,
        timedelta(minutes=settings.access_token_expire_minutes),
        "access",
    )


def create_refresh_token(subject: str) -> str:
    """Create long-lived refresh token for token rotation."""
    settings = get_settings()
    return create_token(
        subject,
        timedelta(days=settings.refresh_token_expire_days),
        "refresh",
    )


def create_invite_token(user_id: int, client_id: str) -> str:
    """
    Create a short-lived invite token for user onboarding.

    - subject  : user_id (str) — identifies which User row to activate
    - client_id: embedded as extra claim — verified on acceptance to prevent
                 token reuse across tenants
    - expiry   : 48 hours — long enough for the invitee to act, short enough
                 to limit exposure if the email is compromised

    Decoded in POST /auth/accept-invite:
      payload["sub"]       → user_id
      payload["type"]      → must be "invite"
      payload["client_id"] → must match the user's client_id
    """
    settings = get_settings()
    return create_token(
        subject=str(user_id),
        expires_delta=timedelta(hours=settings.invite_token_expire_hours),
        token_type="invite",
        extra_claims={"client_id": client_id},
    )


def create_chat_token(client_id: str, session_external_id: str | None = None) -> str:
    """Create short-lived token for public chat clients without exposing tenant API key."""
    if not client_id:
        raise ValueError("Client id must not be empty")

    settings = get_settings()
    now = datetime.now(timezone.utc)
    expire = now + timedelta(minutes=settings.chat_token_expire_minutes)
    payload: dict[str, Any] = {
        "sub": client_id,
        "type": "chat",
        "iat": now,
        "nbf": now,
        "exp": expire,
        "jti": secrets.token_urlsafe(16),
    }
    if session_external_id:
        payload["sid"] = session_external_id

    return jwt.encode(payload, settings.secret_key, algorithm=settings.algorithm)


def decode_token(token: str) -> dict[str, Any]:
    """Decode and validate JWT token signature and expiry."""
    settings = get_settings()
    try:
        return jwt.decode(
            token,
            settings.secret_key,
            algorithms=[settings.algorithm],
            options={"verify_aud": False},
        )
    except JWTError as exc:
        raise ValueError("Invalid token") from exc


# ── WhatsApp HMAC verification ────────────────────────────────────────────────

def verify_hmac_signature(payload: bytes, signature: str, secret: str) -> bool:
    """
    Verify Meta WhatsApp webhook HMAC-SHA256 signature.
    Signature header format: sha256=<hex_digest>
    """
    if not signature or not signature.startswith("sha256="):
        return False

    expected = hmac_lib.new(
        secret.encode(),
        payload,
        hashlib.sha256,
    ).hexdigest()
    provided = signature.removeprefix("sha256=")
    return hmac_lib.compare_digest(expected, provided)


# ── async wrappers ────────────────────────────────────────────────────────────

async def hash_password_async(password: str) -> str:
    """Async wrapper to avoid blocking event loop during bcrypt hashing."""
    return await asyncio.to_thread(hash_password, password)


async def verify_password_async(plain_password: str, hashed_password: str) -> bool:
    """Async wrapper to avoid blocking event loop during bcrypt verification."""
    return await asyncio.to_thread(verify_password, plain_password, hashed_password)