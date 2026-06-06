from fastapi import (
    APIRouter,
    Depends,
    HTTPException,
)

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.dependencies import get_current_user

from app.db.models import (
    BusinessCategory,
    BusinessTemplate,
    RoleEnum,
    User,
)

from app.db.session import get_db

from app.schemas.business_templates import (
    BusinessCategoryOption,
    BusinessCategoryListResponse,
    BusinessTemplatePreview,
)
router = APIRouter(
    prefix="/business-templates",
    tags=["Business Templates"],
)


def _require_admin(user: User) -> None:
    if user.role != RoleEnum.admin:
        raise HTTPException(
            status_code=403,
            detail="Admin access required."
        )

@router.get(
    "/categories",
    response_model=BusinessCategoryListResponse,
)
async def get_business_categories(
    db: AsyncSession = Depends(get_db),
    user: User = Depends(get_current_user),
) -> BusinessCategoryListResponse:

    _require_admin(user)

    templates = (
        await db.execute(
            select(
                BusinessTemplate.category,
                BusinessTemplate.display_name,
            )
            .where(
                BusinessTemplate.is_active.is_(True),
                BusinessTemplate.deleted_at.is_(None),
            )
            .order_by(
                BusinessTemplate.display_name
            )
        )
    ).all()

    return BusinessCategoryListResponse(
        items=[
            BusinessCategoryOption(
                value=row.category.value,
                label=row.display_name,
            )
            for row in templates
        ]
    )

@router.get(
    "/{category}",
    response_model=BusinessTemplatePreview,
)
async def get_business_template(
    category: BusinessCategory,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(get_current_user),
) -> BusinessTemplatePreview:

    _require_admin(user)

    template = (
        await db.execute(
            select(BusinessTemplate)
            .where(
                BusinessTemplate.category == category,
                BusinessTemplate.is_active.is_(True),
                BusinessTemplate.deleted_at.is_(None),
            )
        )
    ).scalar_one_or_none()

    if template is None:
        raise HTTPException(
            status_code=404,
            detail="Business template not found."
        )

    return BusinessTemplatePreview(
        category=template.category.value,
        display_name=template.display_name,

        conversation_mode=template.conversation_mode,

        quick_actions=template.quick_actions,

        supported_languages=template.supported_languages,

        required_lead_fields=template.required_lead_fields,

        bot_tone=template.bot_tone,

        greeting_message=template.greeting_message,

        fallback_message=template.fallback_message,
    )