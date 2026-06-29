from __future__ import annotations

from fastapi import APIRouter, Depends, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.dependencies import get_current_user
from app.db.models import User
from app.db.session import get_db
from app.schemas.flow_builder import (
    BusinessTemplateCreateRequest,
    BusinessTemplateDetail,
    BusinessTemplateExportResponse,
    BusinessTemplateImportRequest,
    BusinessTemplateListResponse,
    BusinessTemplateUpdateRequest,
    FlowBuilderDashboardResponse,
    FlowCreateRequest,
    FlowDetail,
    FlowDependenciesResponse,
    FlowListResponse,
    FlowPreviewRequest,
    FlowPreviewResponse,
    FlowSearchResponse,
    FlowStatisticsResponse,
    FlowTestRequest,
    FlowTestResponse,
    FlowUpdateRequest,
    FlowValidationResponse,
    StepCreateRequest,
    StepListResponse,
    StepMutationResponse,
    StepReorderRequest,
    StepTypeRegistryResponse,
    StepUpdateRequest,
    TranslateRequest,
    TranslateResponse,
)
from app.services.flow_builder_service import FlowBuilderService

router = APIRouter(
    prefix="/flow-builder",
    tags=["Flow Builder"],
)


@router.get("/dashboard", response_model=FlowBuilderDashboardResponse)
async def get_dashboard(
    db: AsyncSession = Depends(get_db),
    user: User = Depends(get_current_user),
) -> FlowBuilderDashboardResponse:
    system_templates, my_templates, recent_flows, stats = await FlowBuilderService.dashboard(db, user)
    return FlowBuilderDashboardResponse(
        system_business_templates=system_templates,
        my_business_templates=my_templates,
        recently_edited_flows=recent_flows,
        statistics=stats,
    )


@router.get("/business-templates", response_model=BusinessTemplateListResponse)
async def list_business_templates(
    db: AsyncSession = Depends(get_db),
    user: User = Depends(get_current_user),
) -> BusinessTemplateListResponse:
    system_templates, my_templates = await FlowBuilderService.list_business_templates(db, user)
    return BusinessTemplateListResponse(
        system_templates=system_templates,
        my_templates=my_templates,
    )


@router.post(
    "/business-templates",
    response_model=BusinessTemplateDetail,
    status_code=status.HTTP_201_CREATED,
)
async def create_business_template(
    payload: BusinessTemplateCreateRequest,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(get_current_user),
) -> BusinessTemplateDetail:
    return await FlowBuilderService.create_business_template(db, user, payload)


@router.get("/business-templates/{template_id}", response_model=BusinessTemplateDetail)
async def get_business_template(
    template_id: str,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(get_current_user),
) -> BusinessTemplateDetail:
    return await FlowBuilderService.get_business_template(db, user, template_id)


@router.put("/business-templates/{template_id}", response_model=BusinessTemplateDetail)
async def update_business_template(
    template_id: str,
    payload: BusinessTemplateUpdateRequest,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(get_current_user),
) -> BusinessTemplateDetail:
    return await FlowBuilderService.update_business_template(db, user, template_id, payload)


@router.delete("/business-templates/{template_id}", response_model=dict[str, bool])
async def delete_business_template(
    template_id: str,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(get_current_user),
) -> dict[str, bool]:
    return await FlowBuilderService.delete_business_template(db, user, template_id)


@router.get("/business-templates/{template_id}/flows", response_model=FlowListResponse)
async def list_flows(
    template_id: str,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(get_current_user),
) -> FlowListResponse:
    system_flows, client_flows = await FlowBuilderService.list_flows(db, user, template_id)
    return FlowListResponse(system_flows=system_flows, client_flows=client_flows)


@router.post(
    "/business-templates/{template_id}/flows",
    response_model=FlowDetail,
    status_code=status.HTTP_201_CREATED,
)
async def create_flow(
    template_id: str,
    payload: FlowCreateRequest,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(get_current_user),
) -> FlowDetail:
    return await FlowBuilderService.create_flow(db, user, template_id, payload)


@router.get("/flows/search", response_model=FlowSearchResponse)
async def search_flows(
    name: str | None = None,
    quick_action: str | None = None,
    intent: str | None = None,
    keyword: str | None = None,
    category: str | None = None,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(get_current_user),
) -> FlowSearchResponse:
    return await FlowBuilderService.search_flows(
        db,
        user,
        name=name,
        quick_action=quick_action,
        intent=intent,
        keyword=keyword,
        category=category,
    )


@router.get("/flows/{flow_id}", response_model=FlowDetail)
async def get_flow(
    flow_id: int,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(get_current_user),
) -> FlowDetail:
    return await FlowBuilderService.get_flow(db, user, flow_id)


@router.put("/flows/{flow_id}", response_model=FlowDetail)
async def update_flow(
    flow_id: int,
    payload: FlowUpdateRequest,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(get_current_user),
) -> FlowDetail:
    return await FlowBuilderService.update_flow(db, user, flow_id, payload)


@router.delete("/flows/{flow_id}", response_model=dict[str, bool])
async def delete_flow(
    flow_id: int,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(get_current_user),
) -> dict[str, bool]:
    return await FlowBuilderService.delete_flow(db, user, flow_id)


@router.post("/system-flows/{flow_id}/clone", response_model=FlowDetail, status_code=status.HTTP_201_CREATED)
async def clone_system_flow(
    flow_id: int,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(get_current_user),
) -> FlowDetail:
    return await FlowBuilderService.clone_system_flow(db, user, flow_id)


@router.post("/flows/{flow_id}/duplicate", response_model=FlowDetail, status_code=status.HTTP_201_CREATED)
async def duplicate_flow(
    flow_id: int,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(get_current_user),
) -> FlowDetail:
    return await FlowBuilderService.duplicate_flow(db, user, flow_id)


@router.post("/flows/{flow_id}/publish", response_model=FlowDetail)
async def publish_flow(
    flow_id: int,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(get_current_user),
) -> FlowDetail:
    return await FlowBuilderService.publish_flow(db, user, flow_id)


@router.post("/flows/{flow_id}/unpublish", response_model=FlowDetail)
async def unpublish_flow(
    flow_id: int,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(get_current_user),
) -> FlowDetail:
    return await FlowBuilderService.unpublish_flow(db, user, flow_id)


@router.get("/flows/{flow_id}/steps", response_model=StepListResponse)
async def list_steps(
    flow_id: int,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(get_current_user),
) -> StepListResponse:
    return await FlowBuilderService.list_steps(db, user, flow_id)


@router.post("/flows/{flow_id}/steps", response_model=StepMutationResponse, status_code=status.HTTP_201_CREATED)
async def create_step(
    flow_id: int,
    payload: StepCreateRequest,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(get_current_user),
) -> StepMutationResponse:
    return await FlowBuilderService.create_step(db, user, flow_id, payload)


@router.put("/flows/{flow_id}/steps/{step_number}", response_model=StepMutationResponse)
async def update_step(
    flow_id: int,
    step_number: int,
    payload: StepUpdateRequest,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(get_current_user),
) -> StepMutationResponse:
    return await FlowBuilderService.update_step(db, user, flow_id, step_number, payload)


@router.delete("/flows/{flow_id}/steps/{step_number}", response_model=StepMutationResponse)
async def delete_step(
    flow_id: int,
    step_number: int,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(get_current_user),
) -> StepMutationResponse:
    return await FlowBuilderService.delete_step(db, user, flow_id, step_number)


@router.post("/flows/{flow_id}/steps/{step_number}/duplicate", response_model=StepMutationResponse, status_code=status.HTTP_201_CREATED)
async def duplicate_step(
    flow_id: int,
    step_number: int,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(get_current_user),
) -> StepMutationResponse:
    return await FlowBuilderService.duplicate_step(db, user, flow_id, step_number)


@router.patch("/flows/{flow_id}/steps/reorder", response_model=StepMutationResponse)
async def reorder_steps(
    flow_id: int,
    payload: StepReorderRequest,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(get_current_user),
) -> StepMutationResponse:
    return await FlowBuilderService.reorder_steps(db, user, flow_id, payload)


@router.post("/flows/{flow_id}/validate", response_model=FlowValidationResponse)
async def validate_flow(
    flow_id: int,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(get_current_user),
) -> FlowValidationResponse:
    return await FlowBuilderService.validate_flow(db, user, flow_id)


@router.post("/flows/{flow_id}/preview", response_model=FlowPreviewResponse)
async def preview_flow(
    flow_id: int,
    payload: FlowPreviewRequest,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(get_current_user),
) -> FlowPreviewResponse:
    return await FlowBuilderService.preview_flow(db, user, flow_id, payload)


@router.post("/flows/{flow_id}/test", response_model=FlowTestResponse)
async def test_flow(
    flow_id: int,
    payload: FlowTestRequest,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(get_current_user),
) -> FlowTestResponse:
    return await FlowBuilderService.test_flow(db, user, flow_id, payload)


@router.get("/step-types", response_model=StepTypeRegistryResponse)
async def get_step_types(
    user: User = Depends(get_current_user),
) -> StepTypeRegistryResponse:
    _ = user
    return await FlowBuilderService.get_step_types()


@router.get("/flows/{flow_id}/statistics", response_model=FlowStatisticsResponse)
async def flow_statistics(
    flow_id: int,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(get_current_user),
) -> FlowStatisticsResponse:
    return await FlowBuilderService.flow_statistics(db, user, flow_id)


@router.get("/flows/{flow_id}/dependencies", response_model=FlowDependenciesResponse)
async def flow_dependencies(
    flow_id: int,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(get_current_user),
) -> FlowDependenciesResponse:
    return await FlowBuilderService.flow_dependencies(db, user, flow_id)


@router.post("/business-templates/{template_id}/duplicate", response_model=BusinessTemplateDetail, status_code=status.HTTP_201_CREATED)
async def duplicate_business_template(
    template_id: str,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(get_current_user),
) -> BusinessTemplateDetail:
    return await FlowBuilderService.duplicate_business_template(db, user, template_id)


@router.get("/business-templates/{template_id}/export", response_model=BusinessTemplateExportResponse)
async def export_business_template(
    template_id: str,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(get_current_user),
) -> BusinessTemplateExportResponse:
    return await FlowBuilderService.export_business_template(db, user, template_id)


@router.post("/business-templates/import", response_model=BusinessTemplateDetail, status_code=status.HTTP_201_CREATED)
async def import_business_template(
    payload: BusinessTemplateImportRequest,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(get_current_user),
) -> BusinessTemplateDetail:
    return await FlowBuilderService.import_business_template(db, user, payload)


@router.post("/translate", response_model=TranslateResponse)
async def translate_text(
    payload: TranslateRequest,
    user: User = Depends(get_current_user),
) -> TranslateResponse:
    # Authentication is required even though translation itself is stateless.
    _ = user
    translations = await FlowBuilderService.translate_text(
        text=payload.text,
        source_language=payload.source_language,
        target_languages=payload.target_languages,
        existing_translations=payload.existing_translations,
        overwrite=payload.overwrite,
    )
    return TranslateResponse(
        source_language=payload.source_language,
        text=payload.text,
        translations=translations,
    )
