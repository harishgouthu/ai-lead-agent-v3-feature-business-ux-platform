from __future__ import annotations

import asyncio
import hashlib
import hmac as hmac_lib
import re
import secrets
from datetime import datetime, timedelta, timezone
from typing import Any

import bcrypt
from jose import JWTError, jwt

from app.core.config import get_settings

_PASSWORD_PREFIX = "bcrypt_sha256$"
_VALID_TOKEN_TYPES = {"access", "refresh", "chat", "invite"}


def _prehash_password(password: str) -> bytes:
    return hashlib.sha256(password.encode("utf-8")).hexdigest().encode("utf-8")


def _legacy_truncated_password(password: str) -> bytes:
    password_bytes = password.encode("utf-8")[:72]
    return password_bytes.decode("utf-8", errors="ignore").encode("utf-8")


def hash_password(password: str) -> str:
    hashed = bcrypt.hashpw(_prehash_password(password), bcrypt.gensalt())
    return f"{_PASSWORD_PREFIX}{hashed.decode('utf-8')}"


def verify_password(plain_password: str, hashed_password: str) -> bool:
    if hashed_password.startswith(_PASSWORD_PREFIX):
        stored = hashed_password.removeprefix(_PASSWORD_PREFIX).encode("utf-8")
        return bcrypt.checkpw(_prehash_password(plain_password), stored)
    return bcrypt.checkpw(_legacy_truncated_password(plain_password), hashed_password.encode("utf-8"))


def hash_api_key(api_key: str) -> str:
    return hashlib.sha256(api_key.encode()).hexdigest()


def verify_api_key(api_key: str, api_key_hash: str) -> bool:
    """Verify raw API keys and legacy pre-hashed API-key header usage."""
    candidate = (api_key or "").strip()
    if not candidate or not api_key_hash:
        return False

    if re.fullmatch(r"[a-fA-F0-9]{64}", candidate):
        return hmac_lib.compare_digest(candidate.lower(), str(api_key_hash).lower())

    return hmac_lib.compare_digest(hash_api_key(candidate), api_key_hash)


def create_token(subject: str, expires_delta: timedelta, token_type: str, extra_claims: dict[str, Any] | None = None) -> str:
    if token_type not in _VALID_TOKEN_TYPES:
        raise ValueError(f"Unsupported token type: {token_type!r}. Must be one of {_VALID_TOKEN_TYPES}")
    if not subject:
        raise ValueError("Token subject must not be empty")

    settings = get_settings()
    now = datetime.now(timezone.utc)
    payload: dict[str, Any] = {
        "sub": subject,
        "type": token_type,
        "iat": now,
        "nbf": now,
        "exp": now + expires_delta,
        "jti": secrets.token_urlsafe(16),
    }
    if extra_claims:
        payload.update(extra_claims)

    return jwt.encode(payload, settings.secret_key, algorithm=settings.algorithm)


def create_access_token(subject: str) -> str:
    settings = get_settings()
    return create_token(subject, timedelta(minutes=settings.access_token_expire_minutes), "access")


def create_refresh_token(subject: str) -> str:
    settings = get_settings()
    return create_token(subject, timedelta(days=settings.refresh_token_expire_days), "refresh")


def create_invite_token(user_id: int, client_id: str) -> str:
    settings = get_settings()
    return create_token(
        subject=str(user_id),
        expires_delta=timedelta(hours=settings.invite_token_expire_hours),
        token_type="invite",
        extra_claims={"client_id": client_id},
    )


def create_chat_token(client_id: str, session_external_id: str | None = None) -> str:
    if not client_id:
        raise ValueError("Client id must not be empty")

    settings = get_settings()
    now = datetime.now(timezone.utc)
    payload: dict[str, Any] = {
        "sub": client_id,
        "type": "chat",
        "iat": now,
        "nbf": now,
        "exp": now + timedelta(minutes=settings.chat_token_expire_minutes),
        "jti": secrets.token_urlsafe(16),
    }
    if session_external_id:
        payload["sid"] = session_external_id

    return jwt.encode(payload, settings.secret_key, algorithm=settings.algorithm)


def decode_token(token: str) -> dict[str, Any]:
    settings = get_settings()
    try:
        return jwt.decode(token, settings.secret_key, algorithms=[settings.algorithm], options={"verify_aud": False})
    except JWTError as exc:
        raise ValueError("Invalid token") from exc


def verify_hmac_signature(payload: bytes, signature: str, secret: str) -> bool:
    if not signature or not signature.startswith("sha256="):
        return False

    expected = hmac_lib.new(secret.encode(), payload, hashlib.sha256).hexdigest()
    provided = signature.removeprefix("sha256=")
    return hmac_lib.compare_digest(expected, provided)


async def hash_password_async(password: str) -> str:
    return await asyncio.to_thread(hash_password, password)


async def verify_password_async(plain_password: str, hashed_password: str) -> bool:
    return await asyncio.to_thread(verify_password, plain_password, hashed_password)
