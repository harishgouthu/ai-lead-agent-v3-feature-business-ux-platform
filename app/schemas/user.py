from __future__ import annotations

from datetime import datetime
import re
from typing import Optional

from pydantic import BaseModel, EmailStr, field_validator

from app.db.models import RoleEnum


# ───────────────── REQUEST SCHEMAS ─────────────────


class UserCreate(BaseModel):
    email: EmailStr
    password: str
    company_name: Optional[str] = None

    model_config = {
        "extra": "forbid",
        "str_strip_whitespace": True,
    }

    @field_validator("password")
    @classmethod
    def password_strength(cls, v: str) -> str:
        if len(v) < 8:
            raise ValueError("Password must be at least 8 characters.")
        return v

    @field_validator("company_name")
    @classmethod
    def normalize_company_name(cls, v: str | None) -> str | None:
        if v is None:
            return None
        v = v.strip()
        return v or None

class UserLogin(BaseModel):
    email: EmailStr
    password: str
    client_slug: str | None = None

    @field_validator("password")
    @classmethod
    def password_not_empty(cls, v: str) -> str:
        if not v.strip():
            raise ValueError("Password cannot be empty.")
        return v

    @field_validator("client_slug")
    @classmethod
    def slug_valid(cls, v: str | None) -> str | None:
        if v is None:
            return v
        v = v.strip().lower()
        if not v:
            return None
        if not re.match(r"^[a-z0-9-]+$", v):
            raise ValueError("client_slug may only contain lowercase letters, numbers, and hyphens.")
        return v

class RefreshRequest(BaseModel):
    refresh_token: str


# ───────────────── RESPONSE SCHEMAS ─────────────────


class TokenPair(BaseModel):
    access_token: str
    refresh_token: str
    token_type: str = "bearer"
    client_api_key: str | None = None


class UserOut(BaseModel):
    id: int
    email: EmailStr
    role: RoleEnum
    client_id: str | None
    is_active: bool
    created_at: datetime

    model_config = {
        "from_attributes": True,
        "extra": "ignore",
    }
