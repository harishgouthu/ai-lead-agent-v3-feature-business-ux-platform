from __future__ import annotations

from app.core.encryption import encrypt_token

"""
clients.py — Tenant (Client) Management Router
"""
import logging

logger = logging.getLogger(__name__)
import re
import secrets

from fastapi import APIRouter, Depends, HTTPException, Query, Response, status
from pydantic import BaseModel, EmailStr
from sqlalchemy import func, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.dependencies import get_current_user
from app.core.security import hash_api_key, hash_password_async
from app.db.models import (
    Client,
    RefreshToken,
    RoleEnum,
    User,
    BusinessTemplate,
    ChatFlowTemplate,
)
from app.db.session import get_db
from app.schemas.client import ClientCreate, ClientListResponse, ClientResponse, ClientUpdate
from app.services.email import email_service
from app.core.security import create_invite_token
router = APIRouter()


# ── auth guards ────────────────────────────────────────────────────────────────

def _require_admin(user: User) -> None:
    if user.role != RoleEnum.admin:
        raise HTTPException(status_code=403, detail="Admin access required.")


def _require_admin_or_scoped_owner(user: User, client_id: str) -> None:
    if user.role == RoleEnum.admin:
        return
    if user.role == RoleEnum.owner and user.client_id == client_id:
        return
    raise HTTPException(status_code=403, detail="Not authorized for this tenant.")


# ── slug helper ────────────────────────────────────────────────────────────────

def _slugify(value: str) -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", value.strip().lower()).strip("-")
    return slug or "tenant"


async def _build_unique_slug(db: AsyncSession, company_name: str) -> str:
    base = _slugify(company_name)
    slug = base
    i = 1
    while (
        await db.execute(select(Client.id).where(Client.slug == slug))
    ).scalar_one_or_none() is not None:
        i += 1
        slug = f"{base}-{i}"
    return slug


# ── create tenant ──────────────────────────────────────────────────────────────




@router.post(
    "",
    response_model=dict,
    status_code=status.HTTP_201_CREATED,
)
async def create_client(
    payload: ClientCreate,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(get_current_user),
) -> dict:
    _require_admin(user)

    slug = payload.slug or await _build_unique_slug(
        db,
        payload.name,
    )

    slug_exists = (
        await db.execute(
            select(Client.id).where(
                Client.slug == slug,
                Client.deleted_at.is_(None),
            )
        )
    ).scalar_one_or_none()

    if slug_exists:
        raise HTTPException(
            status_code=409,
            detail="Client slug already exists.",
        )

    normalized_owner_email = (
        payload.owner_email.strip().lower()
    )

    api_key = secrets.token_urlsafe(32)

    # --------------------------------------------------------------
    # Load Business Template
    # --------------------------------------------------------------

    template = None

    if payload.business_category:
        template = (
            await db.execute(
                select(BusinessTemplate).where(
                    BusinessTemplate.category
                    == payload.business_category,
                    BusinessTemplate.is_active.is_(True),
                )
            )
        ).scalar_one_or_none()

    # --------------------------------------------------------------
    # Build Client
    # --------------------------------------------------------------

    client = Client(
        name=payload.name,
        slug=slug,

        # Existing config
        system_prompt=payload.system_prompt,
        bot_tone=payload.bot_tone,
        language=payload.language,
        fallback_message=payload.fallback_message,
        lead_capture_mode=payload.lead_capture_mode,
        required_lead_fields=payload.required_lead_fields,
        working_hours=payload.working_hours,
        notification_config=payload.notification_config,
        allowed_origins=payload.allowed_origins,

        # Business profile
        business_category=payload.business_category,
        supported_languages=payload.supported_languages,

        business_phone=payload.business_phone,
        business_email=payload.business_email,

        website_url=payload.website_url,
        logo_url=payload.logo_url,

        theme_color=payload.theme_color,

        quick_actions=payload.quick_actions,

        api_key_hash=hash_api_key(api_key),
    )
    # --------------------------------------------------------------
    # Apply Template Defaults
    # --------------------------------------------------------------

    if template:

        if not client.quick_actions:
            client.quick_actions = (
                template.quick_actions
            )

        if not client.required_lead_fields:
            client.required_lead_fields = (
                template.required_lead_fields
            )

        if not client.supported_languages:
            client.supported_languages = (
                template.supported_languages
            )

        if not client.system_prompt:
            client.system_prompt = (
                template.default_system_prompt
            )

        if client.bot_tone == "professional":
            client.bot_tone = (
                template.bot_tone
            )

        if (
                client.fallback_message
                == "Our team will contact you soon."
        ):
            client.fallback_message = (
                template.fallback_message
            )

    db.add(client)

    await db.flush()
    selected_templates: list[
        ChatFlowTemplate
    ] = []

    if payload.selected_flow_template_ids:

        result = await db.execute(
            select(ChatFlowTemplate)
            .where(
                ChatFlowTemplate.id.in_(
                    payload.selected_flow_template_ids
                ),
                ChatFlowTemplate.business_category
                == client.business_category,
                ChatFlowTemplate.is_system_template.is_(True),
                ChatFlowTemplate.is_active.is_(True),
                ChatFlowTemplate.deleted_at.is_(None),
            )
        )

        selected_templates = list(
            result.scalars().all()
        )

        if len(selected_templates) != len(
                set(payload.selected_flow_template_ids)
        ):
            raise HTTPException(
                status_code=400,
                detail=(
                    "One or more selected "
                    "flow templates are invalid."
                ),
            )
    for template_flow in selected_templates:
        cloned_flow = ChatFlowTemplate(
            client_id=client.id,

            business_category=(
                template_flow.business_category
            ),

            flow_name=template_flow.flow_name,

            flow_type=template_flow.flow_type,

            version=1,

            display_name=(
                template_flow.display_name
            ),

            description=(
                template_flow.description
            ),

            trigger_quick_actions=(
                template_flow.trigger_quick_actions
            ),

            trigger_intent_types=(
                template_flow.trigger_intent_types
            ),

            trigger_keywords=(
                template_flow.trigger_keywords
            ),

            steps=template_flow.steps,

            total_steps=(
                template_flow.total_steps
            ),

            greeting_message=(
                template_flow.greeting_message
            ),

            completion_message=(
                template_flow.completion_message
            ),

            fallback_message=(
                template_flow.fallback_message
            ),

            auto_trigger_lead_capture=(
                template_flow.auto_trigger_lead_capture
            ),

            required_lead_fields=(
                template_flow.required_lead_fields
            ),

            supported_languages=(
                template_flow.supported_languages
            ),

            priority=(
                template_flow.priority
            ),

            is_active=True,

            is_system_template=False,

            is_recommended=(
                template_flow.is_recommended
            ),
        )

        db.add(cloned_flow)

    await db.flush()
    # --------------------------------------------------------------
    # Create Owner
    # --------------------------------------------------------------

    owner = User(
        email=normalized_owner_email,
        hashed_password="",
        role=RoleEnum.owner,
        client_id=client.id,
        is_active=False,
    )

    db.add(owner)

    try:
        await db.commit()

    except IntegrityError:
        await db.rollback()

        raise HTTPException(
            status_code=409,
            detail="Client slug or owner email conflict.",
        ) from None

    await db.refresh(client)
    await db.refresh(owner)

    # --------------------------------------------------------------
    # Send Invite
    # --------------------------------------------------------------

    invite_token = create_invite_token(
        user_id=owner.id,
        client_id=client.id,
    )

    try:
        await email_service.send_owner_invite(
            to_email=normalized_owner_email,
            invite_token=invite_token,
            tenant_name=payload.name,
        )
    except Exception:
        logger.exception(
            "owner_invite_email_failed",
            extra={
                "client_id": client.id,
                "owner_email": owner.email,
            },
        )

    return {
        "client": ClientResponse.model_validate(client),
        "api_key": api_key,
        "owner_id": owner.id,
        "owner_email": owner.email,
    }

@router.get("", response_model=ClientListResponse)
async def list_clients(
    skip: int = Query(default=0, ge=0),
    limit: int = Query(default=50, ge=1, le=200),
    db: AsyncSession = Depends(get_db),
    user: User = Depends(get_current_user),
) -> ClientListResponse:
    _require_admin(user)

    total = (await db.execute(select(func.count(Client.id)))).scalar_one()
    rows = (
        await db.execute(
            select(Client)
            .order_by(Client.created_at.desc())
            .offset(skip)
            .limit(limit)
        )
    ).scalars().all()

    return ClientListResponse(
        items=[ClientResponse.model_validate(row) for row in rows],
        total=int(total),
        skip=skip,
        limit=limit,
    )


@router.get("/{client_id}", response_model=ClientResponse)
async def get_client(
    client_id: str,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(get_current_user),
) -> ClientResponse:
    _require_admin_or_scoped_owner(user, client_id)

    client = (
        await db.execute(select(Client).where(Client.id == client_id))
    ).scalar_one_or_none()
    if client is None:
        raise HTTPException(status_code=404, detail="Client not found.")

    return ClientResponse.model_validate(client)

@router.patch("/{client_id}", response_model=ClientResponse)
async def update_client(
    client_id: str,
    payload: ClientUpdate,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(get_current_user),
) -> ClientResponse:
    _require_admin_or_scoped_owner(
        user,
        client_id,
    )

    client = (
        await db.execute(
            select(Client).where(
                Client.id == client_id
            )
        )
    ).scalar_one_or_none()

    if client is None:
        raise HTTPException(
            status_code=404,
            detail="Client not found.",
        )

    updates = payload.model_dump(
        exclude_unset=True
    )

    #
    # Slug validation
    #
    if (
        "slug" in updates
        and updates["slug"] != client.slug
    ):
        slug_conflict = (
            await db.execute(
                select(Client.id).where(
                    Client.slug == updates["slug"],
                    Client.id != client.id,
                )
            )
        ).scalar_one_or_none()

        if slug_conflict:
            raise HTTPException(
                status_code=409,
                detail="Client slug already exists.",
            )

    #
    # LLM Settings Validation
    #
    if "llm_settings" in updates:

        llm_settings = (
            updates["llm_settings"]
            or {}
        )

        allowed_providers = {
            "platform",
            "groq",
            "gemini",
            "openai",
        }

        provider = str(
            llm_settings.get(
                "provider",
                "platform",
            )
        ).strip().lower()

        if provider not in allowed_providers:
            raise HTTPException(
                status_code=400,
                detail=(
                    f"Unsupported provider: "
                    f"{provider}"
                ),
            )

        llm_settings.setdefault(
            "enabled",
            True,
        )

        llm_settings.setdefault(
            "provider",
            "platform",
        )

        llm_settings.setdefault(
            "use_client_key",
            False,
        )

        #
        # Encrypt client API key
        #
        raw_api_key = (
            llm_settings.get("api_key")
        )

        use_client_key = (
            llm_settings.get(
                "use_client_key",
                False,
            )
        )

        if (
            use_client_key
            and not raw_api_key
            and not llm_settings.get(
                "encrypted_api_key"
            )
        ):
            raise HTTPException(
                status_code=400,
                detail=(
                    "Client API key "
                    "is required."
                ),
            )

        if raw_api_key:

            try:
                llm_settings[
                    "encrypted_api_key"
                ] = encrypt_token(
                    raw_api_key
                )
            except Exception as exc:
                raise HTTPException(
                    status_code=400,
                    detail=(
                        "Unable to encrypt "
                        "API key."
                    ),
                ) from exc

            #
            # Never store plaintext key
            #
            llm_settings.pop(
                "api_key",
                None,
            )

        updates[
            "llm_settings"
        ] = llm_settings

    #
    # Apply updates
    #
    for key, value in updates.items():
        setattr(
            client,
            key,
            value,
        )

    try:
        await db.commit()

    except IntegrityError:
        await db.rollback()

        raise HTTPException(
            status_code=409,
            detail="Client slug already exists.",
        ) from None

    except Exception:
        await db.rollback()
        raise

    await db.refresh(client)

    return ClientResponse.model_validate(
        client
    )

@router.post("/{client_id}/rotate-key", response_model=dict)
async def rotate_api_key(
    client_id: str,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(get_current_user),
) -> dict:
    """Rotate tenant API key. Old key is immediately invalidated. New key shown once."""
    _require_admin_or_scoped_owner(user, client_id)

    client = (
        await db.execute(select(Client).where(Client.id == client_id))
    ).scalar_one_or_none()
    if client is None:
        raise HTTPException(status_code=404, detail="Client not found.")

    new_api_key = secrets.token_urlsafe(32)
    client.api_key_hash = hash_api_key(new_api_key)

    await db.commit()
    return {"api_key": new_api_key}


@router.patch("/{client_id}/deactivate", status_code=status.HTTP_204_NO_CONTENT)
async def deactivate_client(
    client_id: str,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(get_current_user),
) -> Response:
    """
    Admin-only soft-deactivate. Revokes all tenant user sessions.
    Named 'deactivate' not 'delete' to be explicit about soft-delete semantics.
    """
    _require_admin(user)

    client = (
        await db.execute(select(Client).where(Client.id == client_id))
    ).scalar_one_or_none()
    if client is None:
        raise HTTPException(status_code=404, detail="Client not found.")

    if not client.is_active:
        raise HTTPException(status_code=409, detail="Client is already deactivated.")

    client.is_active = False

    tenant_user_ids = (
        await db.execute(select(User.id).where(User.client_id == client_id))
    ).scalars().all()

    if tenant_user_ids:
        await db.execute(
            update(RefreshToken)
            .where(
                RefreshToken.user_id.in_(tenant_user_ids),
                RefreshToken.revoked.is_(False),
            )
            .values(revoked=True)
        )

    await db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)