from __future__ import annotations

import hashlib
import hmac as hmac_lib
from datetime import datetime, timedelta, timezone
from typing import Any

from jose import JWTError, jwt
from passlib.context import CryptContext

from app.core.config import get_settings

# ── password hashing (bcrypt) ─────────────────────────────────────────────────
pwd_context = CryptContext(schemes=["bcrypt"], deprecated="auto")


def hash_password(password: str) -> str:
    """Hash password using bcrypt. Max 72 bytes."""
    # bcrypt has 72 byte limit — truncate safely
    password_bytes = password.encode("utf-8")[:72]
    return pwd_context.hash(password_bytes.decode("utf-8", errors="ignore"))


def verify_password(plain_password: str, hashed_password: str) -> bool:
    """Verify plain password against bcrypt hash."""
    plain_bytes = plain_password.encode("utf-8")[:72]
    truncated = plain_bytes.decode("utf-8", errors="ignore")
    return pwd_context.verify(truncated, hashed_password)


# ── API key hashing (SHA-256) ─────────────────────────────────────────────────
def hash_api_key(api_key: str) -> str:
    """
    Hash API key using SHA-256.
    No length limit unlike bcrypt.
    Raw key shown once — only hash stored in DB.
    """
    return hashlib.sha256(api_key.encode()).hexdigest()


def verify_api_key(api_key: str, api_key_hash: str) -> bool:
    """Verify API key using constant-time comparison."""
    return hmac_lib.compare_digest(hash_api_key(api_key), api_key_hash)


# ── JWT tokens ────────────────────────────────────────────────────────────────
def create_token(subject: str, expires_delta: timedelta, token_type: str) -> str:
    """Create a signed JWT token."""
    settings = get_settings()
    expire = datetime.now(timezone.utc) + expires_delta
    payload: dict[str, Any] = {
        "sub": subject,
        "exp": expire,
        "type": token_type,
    }
    return jwt.encode(payload, settings.secret_key, algorithm=settings.algorithm)


def create_access_token(subject: str) -> str:
    """Create short-lived access token (15 minutes)."""
    settings = get_settings()
    return create_token(
        subject,
        timedelta(minutes=settings.access_token_expire_minutes),
        "access",
    )


def create_refresh_token(subject: str) -> str:
    """Create long-lived refresh token (7 days)."""
    settings = get_settings()
    return create_token(
        subject,
        timedelta(days=settings.refresh_token_expire_days),
        "refresh",
    )


def decode_token(token: str) -> dict[str, Any]:
    """Decode and validate JWT token."""
    settings = get_settings()
    try:
        return jwt.decode(
            token,
            settings.secret_key,
            algorithms=[settings.algorithm],
        )
    except JWTError as exc:
        raise ValueError("Invalid token") from exc


# ── WhatsApp HMAC verification ────────────────────────────────────────────────
def verify_hmac_signature(payload: bytes, signature: str, secret: str) -> bool:
    """
    Verify Meta WhatsApp webhook HMAC-SHA256 signature.
    Signature header format: sha256=<hex_digest>
    """
    expected = hmac_lib.new(
        secret.encode(),
        payload,
        hashlib.sha256,
    ).hexdigest()
    # remove sha256= prefix from header value
    clean_signature = signature.replace("sha256=", "")
    return hmac_lib.compare_digest(expected, clean_signature)