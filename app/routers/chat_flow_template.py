from fastapi import (
    APIRouter,
    Depends,
    HTTPException,
    status,
)

from sqlalchemy.ext.asyncio import (
    AsyncSession,
)

from app.db.session import get_db

from app.db.models import (
    BusinessCategory,
)

from app.schemas.chat_flow_template import (
    ChatFlowTemplateDetailResponse,
    ChatFlowTemplateListItem,
    ChatFlowTemplateListResponse,
)

from app.services.chat_flow_template_service import (
    ChatFlowTemplateService,
)

router = APIRouter(
    prefix="/chat-flow-templates",
    tags=["Chat Flow Templates"],
)







@router.get(
    "/categories/{category}",
    response_model=
    ChatFlowTemplateListResponse,
)
async def get_templates_by_category(
    category: BusinessCategory,
    db: AsyncSession = Depends(
        get_db
    ),
):

    templates = (
        await ChatFlowTemplateService
        .get_templates_by_category(
            db=db,
            category=category,
        )
    )

    return ChatFlowTemplateListResponse(
        items=[
            ChatFlowTemplateListItem(
                id=t.id,
                business_category=t.business_category.value,
                flow_name=t.flow_name,
                display_name=t.display_name,
                description=t.description,
                flow_type=t.flow_type,
                total_steps=t.total_steps,
                priority=t.priority,
                is_recommended=t.is_recommended,
                trigger_quick_actions=
                t.trigger_quick_actions,
                supported_languages=
                t.supported_languages,
            )
            for t in templates
        ]
    )

@router.get(
    "/{template_id}",
    response_model=
    ChatFlowTemplateDetailResponse,
)
async def get_template(
    template_id: int,
    db: AsyncSession = Depends(
        get_db
    ),
):

    template = (
        await ChatFlowTemplateService
        .get_template(
            db=db,
            template_id=template_id,
        )
    )

    if not template:
        raise HTTPException(
            status_code=404,
            detail="Flow template not found.",
        )

    return ChatFlowTemplateDetailResponse.model_validate(
        template
    )