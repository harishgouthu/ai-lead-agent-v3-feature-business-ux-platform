from __future__ import annotations

from datetime import datetime

from pydantic import BaseModel, EmailStr, field_validator

from app.db.models import RoleEnum


# ── request schemas ───────────────────────────────────────────────────────────

class UserCreate(BaseModel):
    email: EmailStr
    password: str
    role: RoleEnum = RoleEnum.viewer
    client_id: str | None = None

    @field_validator("password")
    @classmethod
    def password_strength(cls, v: str) -> str:
        if len(v) < 8:
            raise ValueError("Password must be at least 8 characters.")
        return v


class UserLogin(BaseModel):
    email: EmailStr
    password: str


class TokenPair(BaseModel):
    access_token: str
    refresh_token: str
    token_type: str = "bearer"


# ── response schemas ──────────────────────────────────────────────────────────

class UserOut(BaseModel):
    id: int
    email: EmailStr
    role: RoleEnum
    client_id: str | None
    is_active: bool
    created_at: datetime

    model_config = {"from_attributes": True}

class RefreshRequest(BaseModel):
    refresh_token: str


class RefreshRequest(BaseModel):
    refresh_token: str
