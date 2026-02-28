from __future__ import annotations

from datetime import datetime
from typing import Optional

from pydantic import BaseModel, EmailStr, field_validator, model_validator

from app.db.models import RoleEnum


# ───────────────── REQUEST SCHEMAS ─────────────────


class UserCreate(BaseModel):
    email: EmailStr
    password: str
    role: RoleEnum = RoleEnum.viewer
    client_id: Optional[str] = None
    company_name: Optional[str] = None

    @field_validator("password")
    @classmethod
    def password_strength(cls, v: str) -> str:
        if len(v) < 8:
            raise ValueError("Password must be at least 8 characters.")
        return v

    @model_validator(mode="after")
    def validate_role_rules(self):

        if self.role == RoleEnum.owner:
            if not self.company_name:
                raise ValueError("company_name is required when role='owner'.")
            if self.client_id is not None:
                raise ValueError("client_id must not be provided when role='owner'.")

        if self.role == RoleEnum.admin:
            if self.client_id is not None:
                raise ValueError("Admin users cannot belong to a client.")
            if self.company_name is not None:
                raise ValueError("company_name is not allowed for admin users.")

        if self.role == RoleEnum.viewer:
            if self.company_name is not None:
                raise ValueError("company_name is not allowed for viewer users.")

        return self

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

