from __future__ import annotations

import copy
import logging
from datetime import datetime, timezone
from typing import Any

from fastapi import HTTPException, status
from sqlalchemy import func, or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import (
    BusinessTemplate,
    BusinessCategory,
    ChatFlowTemplate,
    Client,
    DynamicSourceDefinition,
    RoleEnum,
    User,
)
from app.schemas.flow_builder import (
    BusinessTemplateCreateRequest,
    BusinessTemplateDetail,
    BusinessTemplateExportResponse,
    BusinessTemplateImportRequest,
    BusinessTemplateSummary,
    BusinessTemplateUpdateRequest,
    DashboardStats,
    FlowCreateRequest,
    FlowDetail,
    FlowDependenciesResponse,
    FlowPreviewRequest,
    FlowPreviewResponse,
    FlowSearchResponse,
    FlowStatisticsResponse,
    FlowSummary,
    FlowTestRequest,
    FlowTestResponse,
    FlowUpdateRequest,
    FlowValidationIssue,
    FlowValidationResponse,
    StepCreateRequest,
    StepListResponse,
    StepMutationResponse,
    StepReorderRequest,
    StepTypeMetadata,
    StepTypeRegistryResponse,
    StepUpdateRequest,
)
from app.services.chat_flow.dynamic_source_definition_service import DynamicSourceDefinitionService
from app.services.translations.translation_helper import SUPPORTED_LANGUAGES, TranslationHelper

logger = logging.getLogger(__name__)

CLIENT_TEMPLATE_PREFIX = "client:"
SYSTEM_TEMPLATE_PREFIX = "system:"
SUPPORTED_LANGUAGE_SET = set(SUPPORTED_LANGUAGES)
RUNTIME_STEP_TYPES = {"question", "retrieval", "message", "confirmation"}
REGISTERED_STEP_TYPES = {
    "message", "question", "options", "confirmation", "end",
    "retrieval", "llm_prompt", "summarize",
    "condition", "jump", "switch", "set_variable",
    "lead_capture", "human_handoff", "appointment", "payment",
    "api_call", "webhook",
    "email", "sms", "whatsapp",
    "typing_indicator", "delay", "carousel", "media",
    "file_upload", "date_picker", "location_picker",
}


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


def _require_scoped_client(user: User) -> str:
    if user.role == RoleEnum.admin and user.client_id:
        return user.client_id
    if user.role in (RoleEnum.owner, RoleEnum.viewer) and user.client_id:
        return user.client_id
    raise HTTPException(
        status_code=status.HTTP_403_FORBIDDEN,
        detail="Flow builder requires a tenant-scoped user.",
    )


def _require_editor(user: User) -> str:
    client_id = _require_scoped_client(user)
    if user.role not in (RoleEnum.owner, RoleEnum.admin):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Owner access required.",
        )
    return client_id


def _validate_languages(languages: list[str]) -> None:
    invalid = sorted(set(languages) - SUPPORTED_LANGUAGE_SET)
    if invalid:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Unsupported languages: {', '.join(invalid)}.",
        )


def _business_template_id_for_system(template_id: int) -> str:
    return f"{SYSTEM_TEMPLATE_PREFIX}{template_id}"


def _step_dicts(steps: list[Any]) -> list[dict[str, Any]]:
    return [
        step.model_dump(exclude_none=True) if hasattr(step, "model_dump") else dict(step)
        for step in steps
    ]


def _business_template_response_id(template: BusinessTemplate) -> str:
    if template.client_id is None:
        return _business_template_id_for_system(template.id)
    return f"{CLIENT_TEMPLATE_PREFIX}{template.id}"


def _business_template_source(template: BusinessTemplate) -> str:
    return "system" if template.client_id is None else "client"


def _business_summary_from_template(template: BusinessTemplate) -> BusinessTemplateSummary:
    return BusinessTemplateSummary(
        id=_business_template_response_id(template),
        source=_business_template_source(template),
        category=template.category.value,
        display_name=template.display_name,
        description=template.description,
        conversation_mode=template.conversation_mode,
        quick_actions=template.quick_actions,
        supported_languages=template.supported_languages,
        required_lead_fields=template.required_lead_fields,
        bot_tone=template.bot_tone,
        is_active=template.is_active,
        updated_at=template.updated_at,
    )


def _business_detail_from_template(template: BusinessTemplate) -> BusinessTemplateDetail:
    summary = _business_summary_from_template(template).model_dump()
    return BusinessTemplateDetail(
        **summary,
        greeting_message=template.greeting_message,
        lead_trigger_message=template.lead_trigger_message,
        post_lead_message=template.post_lead_message,
        fallback_message=template.fallback_message,
        default_system_prompt=template.default_system_prompt,
    )


def _flow_summary(flow: ChatFlowTemplate) -> FlowSummary:
    return FlowSummary(
        id=flow.id,
        source="system" if flow.is_system_template else "client",
        business_category=flow.business_category.value,
        flow_name=flow.flow_name,
        display_name=flow.display_name,
        description=flow.description,
        flow_type=flow.flow_type,
        total_steps=flow.total_steps,
        priority=flow.priority,
        is_recommended=flow.is_recommended,
        is_active=flow.is_active,
        is_published=flow.is_active,
        trigger_quick_actions=flow.trigger_quick_actions,
        supported_languages=flow.supported_languages,
        updated_at=flow.updated_at,
    )


def _flow_detail(flow: ChatFlowTemplate) -> FlowDetail:
    summary = _flow_summary(flow).model_dump()
    return FlowDetail(
        **summary,
        version=flow.version,
        greeting_message=flow.greeting_message,
        completion_message=flow.completion_message,
        fallback_message=flow.fallback_message,
        trigger_intent_types=flow.trigger_intent_types,
        trigger_keywords=flow.trigger_keywords,
        required_lead_fields=flow.required_lead_fields,
        auto_trigger_lead_capture=flow.auto_trigger_lead_capture,
        steps=flow.steps,
        created_at=flow.created_at,
    )


class FlowBuilderService:
    @staticmethod
    async def get_client(db: AsyncSession, user: User, *, editor: bool = False) -> Client:
        client_id = _require_editor(user) if editor else _require_scoped_client(user)
        client = (
            await db.execute(
                select(Client).where(
                    Client.id == client_id,
                    Client.deleted_at.is_(None),
                )
            )
        ).scalar_one_or_none()
        if client is None:
            raise HTTPException(status_code=404, detail="Client not found.")
        return client

    @staticmethod
    async def list_business_templates(db: AsyncSession, user: User) -> tuple[list[BusinessTemplateSummary], list[BusinessTemplateSummary]]:
        client = await FlowBuilderService.get_client(db, user)
        system_templates = (
            await db.execute(
                select(BusinessTemplate)
                .where(
                    BusinessTemplate.is_active.is_(True),
                    BusinessTemplate.deleted_at.is_(None),
                    BusinessTemplate.client_id.is_(None),
                )
                .order_by(BusinessTemplate.display_order.asc(), BusinessTemplate.display_name.asc())
            )
        ).scalars().all()
        client_templates = (
            await db.execute(
                select(BusinessTemplate)
                .where(
                    BusinessTemplate.client_id == client.id,
                    BusinessTemplate.deleted_at.is_(None),
                )
                .order_by(BusinessTemplate.updated_at.desc())
            )
        ).scalars().all()
        return (
            [_business_summary_from_template(template) for template in system_templates],
            [_business_summary_from_template(template) for template in client_templates],
        )

    @staticmethod
    async def dashboard(db: AsyncSession, user: User) -> tuple[list[BusinessTemplateSummary], list[BusinessTemplateSummary], list[FlowSummary], DashboardStats]:
        client = await FlowBuilderService.get_client(db, user)
        system_templates, my_templates = await FlowBuilderService.list_business_templates(db, user)
        recent_flows = (
            await db.execute(
                select(ChatFlowTemplate)
                .where(
                    ChatFlowTemplate.client_id == client.id,
                    ChatFlowTemplate.deleted_at.is_(None),
                )
                .order_by(ChatFlowTemplate.updated_at.desc())
                .limit(10)
            )
        ).scalars().all()
        system_flow_count = (
            await db.execute(
                select(func.count(ChatFlowTemplate.id)).where(
                    ChatFlowTemplate.business_template_id.in_(
                        select(BusinessTemplate.id).where(
                            BusinessTemplate.client_id.is_(None),
                            BusinessTemplate.is_active.is_(True),
                            BusinessTemplate.deleted_at.is_(None),
                        )
                    ),
                    ChatFlowTemplate.is_system_template.is_(True),
                    ChatFlowTemplate.is_active.is_(True),
                    ChatFlowTemplate.deleted_at.is_(None),
                )
            )
        ).scalar_one()
        client_flow_count = (
            await db.execute(
                select(func.count(ChatFlowTemplate.id)).where(
                    ChatFlowTemplate.client_id == client.id,
                    ChatFlowTemplate.deleted_at.is_(None),
                )
            )
        ).scalar_one()
        published_count = (
            await db.execute(
                select(func.count(ChatFlowTemplate.id)).where(
                    ChatFlowTemplate.client_id == client.id,
                    ChatFlowTemplate.is_active.is_(True),
                    ChatFlowTemplate.deleted_at.is_(None),
                )
            )
        ).scalar_one()
        stats = DashboardStats(
            system_template_count=len(system_templates),
            my_template_count=len(my_templates),
            system_flow_count=int(system_flow_count),
            client_flow_count=int(client_flow_count),
            published_flow_count=int(published_count),
            draft_flow_count=max(int(client_flow_count) - int(published_count), 0),
        )
        return system_templates, my_templates, [_flow_summary(flow) for flow in recent_flows], stats

    @staticmethod
    async def get_business_template(db: AsyncSession, user: User, template_id: str) -> BusinessTemplateDetail:
        client = await FlowBuilderService.get_client(db, user)
        template = await FlowBuilderService._get_business_template(db, client, template_id)
        return _business_detail_from_template(template)

    @staticmethod
    async def create_business_template(
            db: AsyncSession,
            user: User,
            payload: BusinessTemplateCreateRequest,
    ) -> BusinessTemplateDetail:
        client = await FlowBuilderService.get_client(
            db,
            user,
            editor=True,
        )

        clone_from_system = payload.source_system_template_id is not None

        if clone_from_system:
            source = await FlowBuilderService._get_system_business_template(
                db,
                payload.source_system_template_id,
            )

            template = FlowBuilderService._copy_business_template(
                source,
                client_id=client.id,
            )
            template.display_name = payload.display_name or source.display_name
            template.description = (
                payload.description
                if payload.description is not None
                else source.description
            )

        else:
            _validate_languages(payload.supported_languages)

            template = BusinessTemplate(
                client_id=client.id,
                is_system_template=False,
                is_default=False,
                category=payload.category,
                display_name=payload.display_name,
                description=payload.description,
                conversation_mode=payload.conversation_mode,
                quick_actions=copy.deepcopy(payload.quick_actions),
                greeting_message=payload.greeting_message,
                lead_trigger_message=payload.lead_trigger_message,
                post_lead_message=payload.post_lead_message,
                fallback_message=payload.fallback_message,
                qualification_questions=[],
                intent_keywords=[],
                required_lead_fields=copy.deepcopy(
                    payload.required_lead_fields
                ),
                supported_languages=copy.deepcopy(
                    payload.supported_languages
                ),
                default_system_prompt=payload.default_system_prompt,
                bot_tone=payload.bot_tone,
                is_active=True,
            )

        db.add(template)
        await db.flush()

        cloned_flow_count = 0
        if clone_from_system:
            cloned_flow_count = await FlowBuilderService._clone_system_template_flows(
                db,
                client_id=client.id,
                source_template=source,
                destination_template=template,
            )

        await FlowBuilderService._commit_or_conflict(
            db,
            "Business template already exists.",
        )

        await db.refresh(template)

        logger.info(
            "flow_builder_business_template_saved",
            extra={
                "client_id": client.id,
                "business_template_id": template.id,
                "flow_count": cloned_flow_count,
            },
        )

        return _business_detail_from_template(template)

    @staticmethod
    async def update_business_template(db: AsyncSession, user: User, template_id: str, payload: BusinessTemplateUpdateRequest) -> BusinessTemplateDetail:
        client = await FlowBuilderService.get_client(db, user, editor=True)
        template = await FlowBuilderService._get_business_template(db, client, template_id, editable=True)
        updates = payload.model_dump(exclude_unset=True)
        if "supported_languages" in updates:
            _validate_languages(updates["supported_languages"])
        for field, value in updates.items():
            setattr(template, field, value)
        await db.commit()
        await db.refresh(template)
        logger.info("flow_builder_business_template_updated", extra={"client_id": client.id, "business_template_id": template.id})
        return _business_detail_from_template(template)

    @staticmethod
    async def delete_business_template(db: AsyncSession, user: User, template_id: str) -> dict[str, bool]:
        client = await FlowBuilderService.get_client(db, user, editor=True)
        template = await FlowBuilderService._get_business_template(db, client, template_id, editable=True)
        await FlowBuilderService._validate_business_template_deletable(db, client, template)
        now = _utcnow()
        template.is_active = False
        template.deleted_at = now
        for flow in (
            await db.execute(
                select(ChatFlowTemplate).where(
                    ChatFlowTemplate.business_template_id == template.id,
                    ChatFlowTemplate.client_id == client.id,
                    ChatFlowTemplate.deleted_at.is_(None),
                )
            )
        ).scalars().all():
            flow.is_active = False
            flow.deleted_at = now
        await db.commit()
        logger.info("flow_builder_business_template_deleted", extra={"client_id": client.id, "business_template_id": template.id})
        return {"deleted": True}

    @staticmethod
    async def list_flows(db: AsyncSession, user: User, business_template_id: str) -> tuple[list[FlowSummary], list[FlowSummary]]:
        client = await FlowBuilderService.get_client(db, user)
        business_template = await FlowBuilderService._get_business_template(db, client, business_template_id)
        rows = (
            await db.execute(
                select(ChatFlowTemplate)
                .where(
                    ChatFlowTemplate.business_template_id == business_template.id,
                    ChatFlowTemplate.deleted_at.is_(None),
                    or_(
                        ChatFlowTemplate.is_system_template.is_(True),
                        ChatFlowTemplate.client_id == client.id,
                    ),
                )
                .order_by(ChatFlowTemplate.is_system_template.desc(), ChatFlowTemplate.priority.asc())
            )
        ).scalars().all()
        system_flows = [_flow_summary(flow) for flow in rows if flow.is_system_template and flow.is_active]
        client_flows = [_flow_summary(flow) for flow in rows if flow.client_id == client.id and not flow.is_system_template]
        return system_flows, client_flows

    @staticmethod
    async def create_flow(db: AsyncSession, user: User, business_template_id: str, payload: FlowCreateRequest) -> FlowDetail:
        client = await FlowBuilderService.get_client(db, user, editor=True)
        business_template = await FlowBuilderService._get_business_template(db, client, business_template_id)
        _validate_languages(payload.supported_languages)
        await FlowBuilderService._ensure_unique_flow_name(db, business_template.id, payload.flow_name)
        flow = ChatFlowTemplate(
            client_id=client.id,
            business_template_id=business_template.id,
            business_category=business_template.category,
            flow_name=payload.flow_name,
            flow_type=payload.flow_type,
            version=1,
            display_name=payload.display_name,
            description=payload.description,
            trigger_quick_actions=payload.trigger_quick_actions,
            trigger_intent_types=payload.trigger_intent_types,
            trigger_keywords=payload.trigger_keywords,
            steps=_step_dicts(payload.steps),
            total_steps=len(payload.steps),
            greeting_message=payload.greeting_message,
            completion_message=payload.completion_message,
            fallback_message=payload.fallback_message,
            auto_trigger_lead_capture=payload.auto_trigger_lead_capture,
            required_lead_fields=payload.required_lead_fields,
            supported_languages=payload.supported_languages,
            priority=payload.priority,
            is_active=False,
            is_system_template=False,
            is_recommended=payload.is_recommended,
        )
        db.add(flow)
        await FlowBuilderService._commit_or_conflict(db, "Flow name already exists.")
        await db.refresh(flow)
        logger.info("flow_builder_flow_created", extra={"client_id": client.id, "flow_id": flow.id})
        return _flow_detail(flow)

    @staticmethod
    async def get_flow(db: AsyncSession, user: User, flow_id: int) -> FlowDetail:
        client = await FlowBuilderService.get_client(db, user)
        flow = await FlowBuilderService._get_accessible_flow(db, client, flow_id)
        return _flow_detail(flow)

    @staticmethod
    async def update_flow(db: AsyncSession, user: User, flow_id: int, payload: FlowUpdateRequest) -> FlowDetail:
        client = await FlowBuilderService.get_client(db, user, editor=True)
        flow = await FlowBuilderService._get_client_flow(db, client.id, flow_id)
        updates = payload.model_dump(exclude_unset=True)
        if "supported_languages" in updates:
            _validate_languages(updates["supported_languages"])
        if "flow_name" in updates and updates["flow_name"] != flow.flow_name:
            await FlowBuilderService._ensure_unique_flow_name(
                db,
                flow.business_template_id,
                updates["flow_name"],
                exclude_flow_id=flow.id,
            )
        for field, value in updates.items():
            if field == "steps":
                flow.steps = _step_dicts(payload.steps or [])
                flow.total_steps = len(flow.steps)
            else:
                setattr(flow, field, value)
        flow.version += 1
        await FlowBuilderService._commit_or_conflict(db, "Flow name already exists.")
        await db.refresh(flow)
        logger.info("flow_builder_flow_updated", extra={"client_id": client.id, "flow_id": flow.id})
        return _flow_detail(flow)

    @staticmethod
    async def delete_flow(db: AsyncSession, user: User, flow_id: int) -> dict[str, bool]:
        client = await FlowBuilderService.get_client(db, user, editor=True)
        flow = await FlowBuilderService._get_client_flow(db, client.id, flow_id)
        flow.is_active = False
        flow.deleted_at = _utcnow()
        await db.commit()
        logger.info("flow_builder_flow_deleted", extra={"client_id": client.id, "flow_id": flow.id})
        return {"deleted": True}

    @staticmethod
    async def clone_system_flow(db: AsyncSession, user: User, flow_id: int) -> FlowDetail:
        client = await FlowBuilderService.get_client(db, user, editor=True)
        source = (
            await db.execute(
                select(ChatFlowTemplate).where(
                    ChatFlowTemplate.id == flow_id,
                    ChatFlowTemplate.is_system_template.is_(True),
                    ChatFlowTemplate.is_active.is_(True),
                    ChatFlowTemplate.deleted_at.is_(None),
                )
            )
        ).scalar_one_or_none()
        if source is None:
            raise HTTPException(status_code=404, detail="System flow not found.")
        business_template, precloned_flow = await FlowBuilderService._get_destination_template_for_system_flow(
            db,
            client,
            source,
        )
        if precloned_flow is not None:
            await FlowBuilderService._commit_or_conflict(db, "Flow name already exists.")
            await db.refresh(precloned_flow)
            logger.info(
                "flow_builder_system_flow_cloned",
                extra={
                    "client_id": client.id,
                    "source_flow_id": source.id,
                    "flow_id": precloned_flow.id,
                    "business_template_id": business_template.id,
                },
            )
            return _flow_detail(precloned_flow)
        clone = FlowBuilderService._copy_flow(
            source,
            client_id=client.id,
            business_template_id=business_template.id,
            business_category=business_template.category,
            flow_name=await FlowBuilderService._next_flow_name(
                db,
                business_template.id,
                source.flow_name,
            ),
        )
        db.add(clone)
        await FlowBuilderService._commit_or_conflict(db, "Flow name already exists.")
        await db.refresh(clone)
        logger.info("flow_builder_system_flow_cloned", extra={"client_id": client.id, "source_flow_id": source.id, "flow_id": clone.id})
        return _flow_detail(clone)

    @staticmethod
    async def duplicate_flow(db: AsyncSession, user: User, flow_id: int) -> FlowDetail:
        client = await FlowBuilderService.get_client(db, user, editor=True)
        source = await FlowBuilderService._get_client_flow(db, client.id, flow_id)
        clone = FlowBuilderService._copy_flow(
            source,
            client_id=client.id,
            business_template_id=source.business_template_id,
            business_category=source.business_category,
            flow_name=await FlowBuilderService._next_flow_name(
                db,
                source.business_template_id,
                source.flow_name,
            ),
        )
        db.add(clone)
        await FlowBuilderService._commit_or_conflict(db, "Flow name already exists.")
        await db.refresh(clone)
        logger.info("flow_builder_flow_duplicated", extra={"client_id": client.id, "source_flow_id": source.id, "flow_id": clone.id})
        return _flow_detail(clone)

    @staticmethod
    async def publish_flow(db: AsyncSession, user: User, flow_id: int) -> FlowDetail:
        client = await FlowBuilderService.get_client(db, user, editor=True)
        flow = await FlowBuilderService._get_client_flow(db, client.id, flow_id, include_inactive=True)
        await FlowBuilderService._validate_publishable(db, flow)
        flow.is_active = True
        await db.commit()
        await db.refresh(flow)
        logger.info("flow_builder_flow_published", extra={"client_id": client.id, "flow_id": flow.id})
        return _flow_detail(flow)

    @staticmethod
    async def unpublish_flow(db: AsyncSession, user: User, flow_id: int) -> FlowDetail:
        client = await FlowBuilderService.get_client(db, user, editor=True)
        flow = await FlowBuilderService._get_client_flow(db, client.id, flow_id, include_inactive=True)
        flow.is_active = False
        await db.commit()
        await db.refresh(flow)
        logger.info("flow_builder_flow_unpublished", extra={"client_id": client.id, "flow_id": flow.id})
        return _flow_detail(flow)

    @staticmethod
    async def list_steps(db: AsyncSession, user: User, flow_id: int) -> StepListResponse:
        client = await FlowBuilderService.get_client(db, user)
        flow = await FlowBuilderService._get_accessible_flow(db, client, flow_id)
        steps = FlowBuilderService._ordered_steps(flow.steps or [])
        return FlowBuilderService._steps_response(flow, steps)

    @staticmethod
    async def create_step(db: AsyncSession, user: User, flow_id: int, payload: StepCreateRequest) -> StepMutationResponse:
        client = await FlowBuilderService.get_client(db, user, editor=True)
        flow = await FlowBuilderService._get_client_flow(db, client.id, flow_id, include_inactive=True)
        FlowBuilderService._check_expected_version(flow, payload.expected_version)
        steps = FlowBuilderService._ordered_steps(flow.steps or [])
        insert_at = min(max((payload.position or len(steps) + 1) - 1, 0), len(steps))
        new_step = FlowBuilderService._normalize_step(payload.step.model_dump(exclude_none=True), insert_at + 1)
        steps.insert(insert_at, new_step)
        steps = FlowBuilderService._renumber_steps(steps)
        await FlowBuilderService._validate_step_list(db, client.id, flow, steps, raise_on_error=True)
        FlowBuilderService._save_steps(flow, steps)
        await db.commit()
        await db.refresh(flow)
        logger.info("flow_builder_step_created", extra={"client_id": client.id, "flow_id": flow.id})
        return FlowBuilderService._steps_response(flow, steps, updated_step=steps[insert_at])

    @staticmethod
    async def update_step(db: AsyncSession, user: User, flow_id: int, step_number: int, payload: StepUpdateRequest) -> StepMutationResponse:
        client = await FlowBuilderService.get_client(db, user, editor=True)
        flow = await FlowBuilderService._get_client_flow(db, client.id, flow_id, include_inactive=True)
        FlowBuilderService._check_expected_version(flow, payload.expected_version)
        steps = FlowBuilderService._ordered_steps(flow.steps or [])
        index = FlowBuilderService._step_index(steps, step_number)
        updated = FlowBuilderService._normalize_step(payload.step.model_dump(exclude_none=True), step_number)
        steps[index] = updated
        steps = FlowBuilderService._renumber_steps(steps)
        await FlowBuilderService._validate_step_list(db, client.id, flow, steps, raise_on_error=True)
        FlowBuilderService._save_steps(flow, steps)
        await db.commit()
        await db.refresh(flow)
        logger.info("flow_builder_step_updated", extra={"client_id": client.id, "flow_id": flow.id, "step_number": step_number})
        return FlowBuilderService._steps_response(flow, steps, updated_step=steps[index])

    @staticmethod
    async def delete_step(db: AsyncSession, user: User, flow_id: int, step_number: int) -> StepMutationResponse:
        client = await FlowBuilderService.get_client(db, user, editor=True)
        flow = await FlowBuilderService._get_client_flow(db, client.id, flow_id, include_inactive=True)
        steps = FlowBuilderService._ordered_steps(flow.steps or [])
        index = FlowBuilderService._step_index(steps, step_number)
        removed = steps.pop(index)
        steps = FlowBuilderService._renumber_steps(steps)
        await FlowBuilderService._validate_step_list(db, client.id, flow, steps, raise_on_error=True)
        FlowBuilderService._save_steps(flow, steps)
        await db.commit()
        await db.refresh(flow)
        logger.info("flow_builder_step_deleted", extra={"client_id": client.id, "flow_id": flow.id, "step_number": step_number})
        return FlowBuilderService._steps_response(flow, steps, updated_step=removed)

    @staticmethod
    async def duplicate_step(db: AsyncSession, user: User, flow_id: int, step_number: int) -> StepMutationResponse:
        client = await FlowBuilderService.get_client(db, user, editor=True)
        flow = await FlowBuilderService._get_client_flow(db, client.id, flow_id, include_inactive=True)
        steps = FlowBuilderService._ordered_steps(flow.steps or [])
        index = FlowBuilderService._step_index(steps, step_number)
        duplicate = copy.deepcopy(steps[index])
        steps.insert(index + 1, duplicate)
        steps = FlowBuilderService._renumber_steps(steps)
        await FlowBuilderService._validate_step_list(db, client.id, flow, steps, raise_on_error=True)
        FlowBuilderService._save_steps(flow, steps)
        await db.commit()
        await db.refresh(flow)
        logger.info("flow_builder_step_duplicated", extra={"client_id": client.id, "flow_id": flow.id, "step_number": step_number})
        return FlowBuilderService._steps_response(flow, steps, updated_step=steps[index + 1])

    @staticmethod
    async def reorder_steps(db: AsyncSession, user: User, flow_id: int, payload: StepReorderRequest) -> StepMutationResponse:
        client = await FlowBuilderService.get_client(db, user, editor=True)
        flow = await FlowBuilderService._get_client_flow(db, client.id, flow_id, include_inactive=True)
        FlowBuilderService._check_expected_version(flow, payload.expected_version)
        steps = FlowBuilderService._ordered_steps(flow.steps or [])
        if sorted(payload.step_numbers) != [step["step_number"] for step in steps]:
            raise HTTPException(status_code=422, detail="Reorder payload must include every existing step number exactly once.")
        by_number = {step["step_number"]: step for step in steps}
        reordered = [by_number[number] for number in payload.step_numbers]
        reordered = FlowBuilderService._renumber_steps(reordered)
        await FlowBuilderService._validate_step_list(db, client.id, flow, reordered, raise_on_error=True)
        FlowBuilderService._save_steps(flow, reordered)
        await db.commit()
        await db.refresh(flow)
        logger.info("flow_builder_steps_reordered", extra={"client_id": client.id, "flow_id": flow.id})
        return FlowBuilderService._steps_response(flow, reordered)

    @staticmethod
    async def validate_flow(db: AsyncSession, user: User, flow_id: int) -> FlowValidationResponse:
        client = await FlowBuilderService.get_client(db, user)
        flow = await FlowBuilderService._get_accessible_flow(db, client, flow_id)
        await FlowBuilderService._validate_flow_business_template(db, client, flow)
        return await FlowBuilderService._validate_step_list(db, client.id, flow, flow.steps or [])

    @staticmethod
    async def preview_flow(db: AsyncSession, user: User, flow_id: int, payload: FlowPreviewRequest) -> FlowPreviewResponse:
        client = await FlowBuilderService.get_client(db, user)
        flow = await FlowBuilderService._get_accessible_flow(db, client, flow_id)
        steps = FlowBuilderService._ordered_steps(flow.steps or [])
        rendered_questions = []
        rendered_options = []
        retrieval_summary = []
        for step in steps:
            step_type = FlowBuilderService._step_type(step)
            rendered = FlowBuilderService._render_step_text(step, payload.language)
            if rendered:
                rendered_questions.append({"step_number": step["step_number"], "text": rendered})
            rendered_options.append({"step_number": step["step_number"], "options": FlowBuilderService._render_options(step, payload.language)})
            if step_type == "retrieval":
                retrieval_summary.append({
                    "step_number": step["step_number"],
                    "retrieval_result_key": step.get("retrieval_result_key"),
                    "retrieval_config": step.get("retrieval_config", {}),
                })
        return FlowPreviewResponse(
            flow_id=flow.id,
            flow_version=flow.version,
            execution_graph={
                "nodes": [{"id": step["step_number"], "type": FlowBuilderService._step_type(step)} for step in steps],
                "edges": [{"from": steps[i]["step_number"], "to": steps[i + 1]["step_number"]} for i in range(len(steps) - 1)],
            },
            ordered_steps=steps,
            rendered_questions=rendered_questions,
            rendered_options=rendered_options,
            retrieval_summary=retrieval_summary,
            estimated_execution_path=[step["step_number"] for step in steps],
        )

    @staticmethod
    async def test_flow(db: AsyncSession, user: User, flow_id: int, payload: FlowTestRequest) -> FlowTestResponse:
        client = await FlowBuilderService.get_client(db, user)
        flow = await FlowBuilderService._get_accessible_flow(db, client, flow_id)
        validation = await FlowBuilderService._validate_step_list(db, client.id, flow, flow.steps or [])
        steps = FlowBuilderService._ordered_steps(flow.steps or [])
        current_index = min(max((payload.current_step or 1) - 1, 0), max(len(steps) - 1, 0)) if steps else 0
        current_step = steps[current_index] if steps else None
        variables = dict(payload.variables)
        trace: list[dict[str, Any]] = []
        if current_step and payload.answer and FlowBuilderService._step_type(current_step) == "question" and current_step.get("field_name"):
            variables[current_step["field_name"]] = payload.answer
            trace.append({"event": "answer_applied", "step_number": current_step["step_number"], "field_name": current_step["field_name"]})
        next_step = steps[current_index + 1] if current_step and current_index + 1 < len(steps) else None
        response_step = next_step or current_step
        retrieval_query = None
        retrieval_configuration = None
        if response_step and FlowBuilderService._step_type(response_step) == "retrieval":
            retrieval_configuration = response_step.get("retrieval_config", {})
            retrieval_query = str(retrieval_configuration.get("query") or payload.answer or "")
        return FlowTestResponse(
            matched_flow=_flow_summary(flow),
            current_step=current_step,
            next_step=next_step,
            variables=variables,
            retrieval_query=retrieval_query,
            retrieval_configuration=retrieval_configuration,
            rendered_response=FlowBuilderService._render_step_text(response_step or {}, payload.language),
            rendered_options=FlowBuilderService._render_options(response_step or {}, payload.language),
            validation_result=validation,
            execution_trace=trace,
        )

    @staticmethod
    async def get_step_types() -> StepTypeRegistryResponse:
        categories = {
            "message": "Core Conversation", "question": "Core Conversation", "options": "Core Conversation", "confirmation": "Core Conversation", "end": "Core Conversation",
            "retrieval": "AI", "llm_prompt": "AI", "summarize": "AI",
            "condition": "Logic", "jump": "Logic", "switch": "Logic", "set_variable": "Logic",
            "lead_capture": "Business", "human_handoff": "Business", "appointment": "Business", "payment": "Business",
            "api_call": "Integration", "webhook": "Integration",
            "email": "Communication", "sms": "Communication", "whatsapp": "Communication",
            "typing_indicator": "UX", "delay": "UX", "carousel": "UX", "media": "UX",
            "file_upload": "Input", "date_picker": "Input", "location_picker": "Input",
        }
        items = []
        for step_type in categories:
            runtime_supported = step_type in RUNTIME_STEP_TYPES
            items.append(StepTypeMetadata(
                id=step_type,
                display_name=step_type.replace("_", " ").title(),
                description=f"{'Executable' if runtime_supported else 'Registered future'} {step_type.replace('_', ' ')} step.",
                category=categories[step_type],
                icon=FlowBuilderService._step_icon(step_type),
                color=FlowBuilderService._step_color(categories[step_type]),
                supported_fields=FlowBuilderService._supported_fields(step_type),
                validation_rules=FlowBuilderService._validation_rules(step_type),
                runtime_supported=runtime_supported,
                coming_soon=not runtime_supported,
            ))
        return StepTypeRegistryResponse(step_types=items)

    @staticmethod
    async def flow_statistics(db: AsyncSession, user: User, flow_id: int) -> FlowStatisticsResponse:
        client = await FlowBuilderService.get_client(db, user)
        flow = await FlowBuilderService._get_accessible_flow(db, client, flow_id)
        validation = await FlowBuilderService._validate_step_list(db, client.id, flow, flow.steps or [])
        steps = FlowBuilderService._ordered_steps(flow.steps or [])
        return FlowStatisticsResponse(
            flow_id=flow.id,
            total_steps=len(steps),
            question_count=sum(1 for step in steps if FlowBuilderService._step_type(step) == "question"),
            retrieval_count=sum(1 for step in steps if FlowBuilderService._step_type(step) == "retrieval"),
            estimated_completion={"unit": "seconds", "minimum": len(steps) * 5, "maximum": len(steps) * 20},
            validation_status=validation,
        )

    @staticmethod
    async def flow_dependencies(db: AsyncSession, user: User, flow_id: int) -> FlowDependenciesResponse:
        client = await FlowBuilderService.get_client(db, user)
        flow = await FlowBuilderService._get_accessible_flow(db, client, flow_id)
        template = await FlowBuilderService._get_business_template(db, client, str(flow.business_template_id))
        steps = FlowBuilderService._ordered_steps(flow.steps or [])
        dynamic_sources = sorted({step["dynamic_source"] for step in steps if step.get("dynamic_source")})
        variables = sorted({step["field_name"] for step in steps if step.get("field_name")})
        retrieval_sources = sorted({
            str((step.get("retrieval_config") or {}).get("source"))
            for step in steps
            if FlowBuilderService._step_type(step) == "retrieval" and (step.get("retrieval_config") or {}).get("source")
        })
        return FlowDependenciesResponse(
            flow_id=flow.id,
            business_template=_business_summary_from_template(template),
            dynamic_sources=dynamic_sources,
            variables=variables,
            retrieval_sources=retrieval_sources,
            future_api_dependencies=[],
        )

    @staticmethod
    async def search_flows(
        db: AsyncSession,
        user: User,
        *,
        name: str | None = None,
        quick_action: str | None = None,
        intent: str | None = None,
        keyword: str | None = None,
        category: str | None = None,
    ) -> FlowSearchResponse:
        client = await FlowBuilderService.get_client(db, user)
        conditions = [
            ChatFlowTemplate.deleted_at.is_(None),
            or_(ChatFlowTemplate.client_id == client.id, ChatFlowTemplate.is_system_template.is_(True)),
        ]
        if name:
            like = f"%{name}%"
            conditions.append(or_(ChatFlowTemplate.flow_name.ilike(like), ChatFlowTemplate.display_name.ilike(like)))
        if category:
            conditions.append(ChatFlowTemplate.business_category == FlowBuilderService._business_category_from_value(category))
        rows = (await db.execute(select(ChatFlowTemplate).where(*conditions).order_by(ChatFlowTemplate.updated_at.desc()))).scalars().all()
        def matches(flow: ChatFlowTemplate) -> bool:
            if quick_action and quick_action.lower() not in {item.lower() for item in flow.trigger_quick_actions}:
                return False
            if intent and intent.lower() not in {item.lower() for item in flow.trigger_intent_types}:
                return False
            if keyword and keyword.lower() not in {item.lower() for item in flow.trigger_keywords}:
                return False
            return True
        flows = [_flow_summary(flow) for flow in rows if matches(flow)]
        return FlowSearchResponse(flows=flows, total=len(flows))

    @staticmethod
    async def duplicate_business_template(db: AsyncSession, user: User, template_id: str) -> BusinessTemplateDetail:
        client = await FlowBuilderService.get_client(db, user, editor=True)
        source = await FlowBuilderService._get_business_template(db, client, template_id)
        clone = FlowBuilderService._copy_business_template(source, client_id=client.id)
        clone.display_name = await FlowBuilderService._next_business_template_name(db, client.id, source.display_name)
        db.add(clone)
        await db.flush()
        source_flows = (await db.execute(select(ChatFlowTemplate).where(
            ChatFlowTemplate.business_template_id == source.id,
            ChatFlowTemplate.deleted_at.is_(None),
            or_(ChatFlowTemplate.client_id == client.id, ChatFlowTemplate.is_system_template.is_(True)),
        ))).scalars().all()
        for flow in source_flows:
            db.add(FlowBuilderService._copy_flow(
                flow,
                client_id=client.id,
                business_template_id=clone.id,
                business_category=clone.category,
                flow_name=await FlowBuilderService._next_flow_name(db, clone.id, flow.flow_name),
                display_name=flow.display_name,
                is_active=flow.is_active,
                is_recommended=flow.is_recommended,
            ))
        await FlowBuilderService._commit_or_conflict(db, "Business template duplicate failed.")
        await db.refresh(clone)
        return _business_detail_from_template(clone)

    @staticmethod
    async def export_business_template(db: AsyncSession, user: User, template_id: str) -> BusinessTemplateExportResponse:
        client = await FlowBuilderService.get_client(db, user)
        template = await FlowBuilderService._get_business_template(db, client, template_id)
        flows = (await db.execute(select(ChatFlowTemplate).where(
            ChatFlowTemplate.business_template_id == template.id,
            ChatFlowTemplate.deleted_at.is_(None),
            or_(ChatFlowTemplate.client_id == client.id, ChatFlowTemplate.is_system_template.is_(True)),
        ).order_by(ChatFlowTemplate.priority.asc(), ChatFlowTemplate.flow_name.asc()))).scalars().all()
        return BusinessTemplateExportResponse(
            business_template=FlowBuilderService._business_template_export_dict(template),
            flows=[FlowBuilderService._flow_export_dict(flow) for flow in flows],
            steps={flow.flow_name: copy.deepcopy(flow.steps or []) for flow in flows},
        )

    @staticmethod
    async def import_business_template(db: AsyncSession, user: User, payload: BusinessTemplateImportRequest) -> BusinessTemplateDetail:
        client = await FlowBuilderService.get_client(db, user, editor=True)
        data = payload.business_template
        try:
            template = BusinessTemplate(
                client_id=client.id,
                is_system_template=False,
                is_default=False,
                category=FlowBuilderService._business_category_from_value(data.get("category", BusinessCategory.custom.value)),
                display_name=await FlowBuilderService._next_business_template_name(db, client.id, str(data["display_name"])),
                description=data.get("description"),
                conversation_mode=data.get("conversation_mode", "hybrid"),
                quick_actions=copy.deepcopy(data.get("quick_actions", [])),
                greeting_message=data.get("greeting_message", "Hello! How can I help you today?"),
                lead_trigger_message=data.get("lead_trigger_message", "Let me connect you with our team!"),
                post_lead_message=data.get("post_lead_message", "Thank you! Our team will contact you shortly."),
                fallback_message=data.get("fallback_message", "I don't have that information. Let me connect you with our team."),
                qualification_questions=copy.deepcopy(data.get("qualification_questions", [])),
                intent_keywords=copy.deepcopy(data.get("intent_keywords", [])),
                required_lead_fields=copy.deepcopy(data.get("required_lead_fields", [])),
                supported_languages=copy.deepcopy(data.get("supported_languages", ["en"])),
                default_system_prompt=data.get("default_system_prompt", ""),
                bot_tone=data.get("bot_tone", "professional"),
                is_active=True,
            )
        except KeyError as exc:
            raise HTTPException(status_code=422, detail=f"Missing business_template field: {exc.args[0]}.") from exc
        _validate_languages(template.supported_languages)
        db.add(template)
        await db.flush()
        for raw_flow in payload.flows:
            steps = copy.deepcopy(payload.steps.get(raw_flow.get("flow_name"), raw_flow.get("steps", [])))
            normalized_steps = FlowBuilderService._renumber_steps([FlowBuilderService._normalize_step(step, i + 1) for i, step in enumerate(steps)])
            flow = ChatFlowTemplate(
                client_id=client.id,
                business_template_id=template.id,
                business_category=template.category,
                flow_name=await FlowBuilderService._next_flow_name(db, template.id, str(raw_flow["flow_name"])),
                flow_type=raw_flow.get("flow_type", "guided"),
                version=1,
                display_name=raw_flow.get("display_name", raw_flow["flow_name"]),
                description=raw_flow.get("description"),
                trigger_quick_actions=copy.deepcopy(raw_flow.get("trigger_quick_actions", [])),
                trigger_intent_types=copy.deepcopy(raw_flow.get("trigger_intent_types", [])),
                trigger_keywords=copy.deepcopy(raw_flow.get("trigger_keywords", [])),
                steps=normalized_steps,
                total_steps=len(normalized_steps),
                greeting_message=raw_flow.get("greeting_message", "Hello! Let me help you."),
                completion_message=raw_flow.get("completion_message", "Thank you! Let me connect you with our team."),
                fallback_message=raw_flow.get("fallback_message", "I didn't understand. Please select from the options."),
                auto_trigger_lead_capture=raw_flow.get("auto_trigger_lead_capture", True),
                required_lead_fields=copy.deepcopy(raw_flow.get("required_lead_fields", [])),
                supported_languages=copy.deepcopy(raw_flow.get("supported_languages", template.supported_languages)),
                priority=raw_flow.get("priority", 1),
                is_active=raw_flow.get("is_active", False),
                is_system_template=False,
                is_recommended=raw_flow.get("is_recommended", False),
            )
            await FlowBuilderService._validate_step_list(db, client.id, flow, normalized_steps, raise_on_error=True)
            db.add(flow)
        await FlowBuilderService._commit_or_conflict(db, "Business template import failed.")
        await db.refresh(template)
        return _business_detail_from_template(template)

    @staticmethod
    async def translate_text(
        *,
        text: str,
        source_language: str,
        target_languages: list[str],
        existing_translations: dict[str, str],
        overwrite: bool,
    ) -> dict[str, str]:
        _validate_languages([source_language, *target_languages])
        helper = TranslationHelper()
        requested = [language for language in target_languages if overwrite or not existing_translations.get(language)]
        translations = dict(existing_translations)
        if source_language not in translations:
            translations[source_language] = text
        for language in requested:
            if language == source_language:
                translations[language] = text
                continue
            try:
                translations[language] = (
                    await helper.provider.translate(
                        text=text,
                        source_language=source_language,
                        target_language=language,
                    )
                ).strip() or text
            except Exception as exc:
                logger.exception(
                    "flow_builder_translation_failed",
                    extra={
                        "source_language": source_language,
                        "target_language": language,
                        "error": str(exc),
                    },
                )
                translations[language] = text
        logger.info("flow_builder_translation_completed", extra={"source_language": source_language, "target_languages": target_languages})
        return translations

    @staticmethod
    async def _get_system_business_template(db: AsyncSession, template_id: int) -> BusinessTemplate:
        template = (
            await db.execute(
                select(BusinessTemplate).where(
                    BusinessTemplate.id == template_id,
                    BusinessTemplate.client_id.is_(None),
                    BusinessTemplate.is_active.is_(True),
                    BusinessTemplate.deleted_at.is_(None),
                )
            )
        ).scalar_one_or_none()
        if template is None:
            raise HTTPException(status_code=404, detail="Business template not found.")
        return template

    @staticmethod
    def _parse_template_pk(template_id: str, prefix: str | None = None) -> int:
        raw = template_id
        if prefix is not None:
            raw = template_id.removeprefix(prefix)
        try:
            return int(raw)
        except ValueError as exc:
            raise HTTPException(status_code=404, detail="Business template not found.") from exc

    @staticmethod
    def _parse_system_template_id(template_id: str) -> int:
        return FlowBuilderService._parse_template_pk(template_id, SYSTEM_TEMPLATE_PREFIX)

    @staticmethod
    async def _get_business_template(
        db: AsyncSession,
        client: Client,
        template_id: str,
        *,
        editable: bool = False,
    ) -> BusinessTemplate:
        if template_id.startswith(SYSTEM_TEMPLATE_PREFIX):
            conditions = [
                BusinessTemplate.id == FlowBuilderService._parse_template_pk(template_id, SYSTEM_TEMPLATE_PREFIX),
                BusinessTemplate.client_id.is_(None),
            ]
        elif template_id.startswith(CLIENT_TEMPLATE_PREFIX):
            conditions = [
                BusinessTemplate.id == FlowBuilderService._parse_template_pk(template_id, CLIENT_TEMPLATE_PREFIX),
                BusinessTemplate.client_id == client.id,
            ]
        else:
            conditions = [
                BusinessTemplate.id == FlowBuilderService._parse_template_pk(template_id),
                or_(BusinessTemplate.client_id == client.id, BusinessTemplate.client_id.is_(None)),
            ]
        conditions.extend(
            [
                BusinessTemplate.deleted_at.is_(None),
                BusinessTemplate.is_active.is_(True),
            ]
        )
        template = (await db.execute(select(BusinessTemplate).where(*conditions))).scalar_one_or_none()
        if template is None:
            raise HTTPException(status_code=404, detail="Business template not found.")
        if editable and template.client_id != client.id:
            raise HTTPException(status_code=403, detail="System business templates cannot be edited.")
        return template

    @staticmethod
    async def _get_accessible_flow(db: AsyncSession, client: Client, flow_id: int) -> ChatFlowTemplate:
        flow = (
            await db.execute(
                select(ChatFlowTemplate).where(
                    ChatFlowTemplate.id == flow_id,
                    ChatFlowTemplate.deleted_at.is_(None),
                    or_(
                        ChatFlowTemplate.client_id == client.id,
                        ChatFlowTemplate.is_system_template.is_(True),
                    ),
                )
            )
        ).scalar_one_or_none()
        if flow is None:
            raise HTTPException(status_code=404, detail="Flow not found.")
        return flow

    @staticmethod
    async def _get_client_flow(db: AsyncSession, client_id: str, flow_id: int, *, include_inactive: bool = False) -> ChatFlowTemplate:
        conditions = [
            ChatFlowTemplate.id == flow_id,
            ChatFlowTemplate.client_id == client_id,
            ChatFlowTemplate.is_system_template.is_(False),
            ChatFlowTemplate.deleted_at.is_(None),
        ]
        if not include_inactive:
            conditions.append(ChatFlowTemplate.is_active.in_([True, False]))
        flow = (await db.execute(select(ChatFlowTemplate).where(*conditions))).scalar_one_or_none()
        if flow is None:
            raise HTTPException(status_code=404, detail="Client flow not found.")
        return flow

    @staticmethod
    async def _ensure_unique_flow_name(
        db: AsyncSession,
        business_template_id: int,
        flow_name: str,
        *,
        exclude_flow_id: int | None = None,
    ) -> None:
        conditions = [
            ChatFlowTemplate.business_template_id == business_template_id,
            ChatFlowTemplate.flow_name == flow_name,
            ChatFlowTemplate.deleted_at.is_(None),
        ]
        if exclude_flow_id is not None:
            conditions.append(ChatFlowTemplate.id != exclude_flow_id)
        existing_id = (await db.execute(select(ChatFlowTemplate.id).where(*conditions))).scalar_one_or_none()
        if existing_id is not None:
            raise HTTPException(status_code=409, detail="Flow name already exists.")

    @staticmethod
    async def _next_flow_name(db: AsyncSession, business_template_id: int, base_name: str) -> str:
        candidate = f"{base_name}_copy"
        suffix = 2
        while (
            await db.execute(
                select(ChatFlowTemplate.id).where(
                    ChatFlowTemplate.business_template_id == business_template_id,
                    ChatFlowTemplate.flow_name == candidate,
                    ChatFlowTemplate.deleted_at.is_(None),
                )
            )
        ).scalar_one_or_none() is not None:
            candidate = f"{base_name}_copy_{suffix}"
            suffix += 1
        return candidate

    @staticmethod
    def _copy_flow(
        source: ChatFlowTemplate,
        *,
        client_id: str,
        business_template_id: int,
        flow_name: str,
        business_category: Any | None = None,
        display_name: str | None = None,
        is_active: bool = False,
        is_recommended: bool = False,
    ) -> ChatFlowTemplate:
        return ChatFlowTemplate(
            client_id=client_id,
            business_template_id=business_template_id,
            business_category=business_category or source.business_category,
            flow_name=flow_name,
            flow_type=source.flow_type,
            version=1,
            display_name=display_name or f"{source.display_name} Copy",
            description=source.description,
            trigger_quick_actions=copy.deepcopy(source.trigger_quick_actions),
            trigger_intent_types=copy.deepcopy(source.trigger_intent_types),
            trigger_keywords=copy.deepcopy(source.trigger_keywords),
            steps=copy.deepcopy(source.steps),
            total_steps=source.total_steps,
            greeting_message=source.greeting_message,
            completion_message=source.completion_message,
            fallback_message=source.fallback_message,
            auto_trigger_lead_capture=source.auto_trigger_lead_capture,
            required_lead_fields=copy.deepcopy(source.required_lead_fields),
            supported_languages=copy.deepcopy(source.supported_languages),
            priority=source.priority,
            is_active=is_active,
            is_system_template=False,
            is_recommended=is_recommended,
        )

    @staticmethod
    async def _clone_system_template_flows(
        db: AsyncSession,
        *,
        client_id: str,
        source_template: BusinessTemplate,
        destination_template: BusinessTemplate,
    ) -> int:
        system_flows = (
            await db.execute(
                select(ChatFlowTemplate)
                .where(
                    ChatFlowTemplate.business_template_id == source_template.id,
                    ChatFlowTemplate.is_system_template.is_(True),
                    ChatFlowTemplate.deleted_at.is_(None),
                )
                .order_by(
                    ChatFlowTemplate.priority.asc(),
                    ChatFlowTemplate.flow_name.asc(),
                )
            )
        ).scalars().all()

        for system_flow in system_flows:
            db.add(
                FlowBuilderService._copy_flow(
                    system_flow,
                    client_id=client_id,
                    business_template_id=destination_template.id,
                    business_category=destination_template.category,
                    flow_name=system_flow.flow_name,
                    display_name=system_flow.display_name,
                    is_active=system_flow.is_active,
                    is_recommended=system_flow.is_recommended,
                )
            )

        return len(system_flows)

    @staticmethod
    async def _get_destination_template_for_system_flow(
        db: AsyncSession,
        client: Client,
        source_flow: ChatFlowTemplate,
    ) -> tuple[BusinessTemplate, ChatFlowTemplate | None]:
        source_template = (
            await db.execute(
                select(BusinessTemplate).where(
                    BusinessTemplate.id == source_flow.business_template_id,
                    BusinessTemplate.client_id.is_(None),
                    BusinessTemplate.is_active.is_(True),
                    BusinessTemplate.deleted_at.is_(None),
                )
            )
        ).scalar_one_or_none()
        if source_template is None:
            raise HTTPException(status_code=404, detail="System business template not found.")

        destination = (
            await db.execute(
                select(BusinessTemplate)
                .where(
                    BusinessTemplate.client_id == client.id,
                    BusinessTemplate.category == source_template.category,
                    BusinessTemplate.display_name == source_template.display_name,
                    BusinessTemplate.is_active.is_(True),
                    BusinessTemplate.deleted_at.is_(None),
                )
                .order_by(BusinessTemplate.updated_at.desc())
            )
        ).scalars().first()

        if destination is not None:
            return destination, None

        destination = FlowBuilderService._copy_business_template(
            source_template,
            client_id=client.id,
        )
        db.add(destination)
        await db.flush()
        await FlowBuilderService._clone_system_template_flows(
            db,
            client_id=client.id,
            source_template=source_template,
            destination_template=destination,
        )
        precloned_flow = (
            await db.execute(
                select(ChatFlowTemplate).where(
                    ChatFlowTemplate.client_id == client.id,
                    ChatFlowTemplate.business_template_id == destination.id,
                    ChatFlowTemplate.flow_name == source_flow.flow_name,
                    ChatFlowTemplate.deleted_at.is_(None),
                )
            )
        ).scalar_one_or_none()
        return destination, precloned_flow

    @staticmethod
    def _copy_business_template(source: BusinessTemplate, *, client_id: str) -> BusinessTemplate:
        return BusinessTemplate(
            client_id=client_id,
            is_system_template=False,
            is_default=False,
            display_order=source.display_order,
            category=source.category,
            display_name=source.display_name,
            description=source.description,
            conversation_mode=source.conversation_mode,
            quick_actions=copy.deepcopy(source.quick_actions),
            greeting_message=source.greeting_message,
            lead_trigger_message=source.lead_trigger_message,
            post_lead_message=source.post_lead_message,
            fallback_message=source.fallback_message,
            qualification_questions=copy.deepcopy(source.qualification_questions),
            intent_keywords=copy.deepcopy(source.intent_keywords),
            required_lead_fields=copy.deepcopy(source.required_lead_fields),
            supported_languages=copy.deepcopy(source.supported_languages),
            default_system_prompt=source.default_system_prompt,
            bot_tone=source.bot_tone,
            is_active=True,
        )

    @staticmethod
    async def _validate_business_template_deletable(
        db: AsyncSession,
        client: Client,
        template: BusinessTemplate,
    ) -> None:
        _ = db
        _ = client
        _ = template
        blockers: list[str] = []
        if blockers:
            raise HTTPException(
                status_code=409,
                detail=f"Business template is still in use by: {', '.join(blockers)}.",
            )

    @staticmethod
    async def _validate_publishable(db: AsyncSession, flow: ChatFlowTemplate) -> None:
        if not flow.flow_name or not flow.display_name:
            raise HTTPException(status_code=422, detail="Flow name and display name are required before publishing.")
        if not flow.supported_languages:
            raise HTTPException(status_code=422, detail="At least one supported language is required before publishing.")
        _validate_languages(flow.supported_languages)
        steps = flow.steps or []
        numbers = [int(step.get("step_number", 0)) for step in steps if isinstance(step, dict)]
        if len(numbers) != len(steps) or len(numbers) != len(set(numbers)):
            raise HTTPException(status_code=422, detail="Flow steps must have unique numeric step_number values.")
        if numbers and sorted(numbers) != list(range(1, len(numbers) + 1)):
            raise HTTPException(status_code=422, detail="Flow steps must be sequential starting at 1.")
        for step in steps:
            step_type = str(step.get("type") or step.get("step_type") or "question").lower()
            if step_type == "question" and not (step.get("question_key") or step.get("question_text") or step.get("question_translations")):
                raise HTTPException(status_code=422, detail="Question steps require question_key, question_text, or question_translations.")
        await FlowBuilderService._validate_retrieval_sources(db, flow, steps)

    @staticmethod
    def _ordered_steps(steps: list[dict[str, Any]]) -> list[dict[str, Any]]:
        return [FlowBuilderService._normalize_step(step, index + 1) for index, step in enumerate(sorted(copy.deepcopy(steps), key=lambda item: int(item.get("step_number", 0) or 0)))]

    @staticmethod
    def _normalize_step(step: dict[str, Any], step_number: int) -> dict[str, Any]:
        normalized = copy.deepcopy(step)
        step_type = str(normalized.get("step_type") or normalized.get("type") or "question").strip().lower()
        retrieval_config = normalized.get("retrieval_config")
        if retrieval_config is None and normalized.get("retrieval") is not None:
            retrieval_config = normalized.get("retrieval")
        normalized["step_number"] = step_number
        normalized["step_type"] = step_type
        normalized["type"] = step_type
        if retrieval_config is not None:
            normalized["retrieval_config"] = retrieval_config
        normalized.pop("retrieval", None)
        normalized.setdefault("metadata", {})
        normalized.setdefault("options", [])
        normalized.setdefault("question_translations", {})
        return normalized

    @staticmethod
    def _renumber_steps(steps: list[dict[str, Any]]) -> list[dict[str, Any]]:
        return [FlowBuilderService._normalize_step(step, index + 1) for index, step in enumerate(copy.deepcopy(steps))]

    @staticmethod
    def _save_steps(flow: ChatFlowTemplate, steps: list[dict[str, Any]]) -> None:
        flow.steps = copy.deepcopy(steps)
        flow.total_steps = len(steps)
        flow.version += 1

    @staticmethod
    def _steps_response(flow: ChatFlowTemplate, steps: list[dict[str, Any]], updated_step: dict[str, Any] | None = None) -> StepMutationResponse:
        return StepMutationResponse(
            flow_id=flow.id,
            flow_version=flow.version,
            total_steps=len(steps),
            steps=copy.deepcopy(steps),
            metadata={"flow_name": flow.flow_name, "display_name": flow.display_name, "published": flow.is_active},
            updated_step=copy.deepcopy(updated_step) if updated_step is not None else None,
        )

    @staticmethod
    def _step_index(steps: list[dict[str, Any]], step_number: int) -> int:
        for index, step in enumerate(steps):
            if step.get("step_number") == step_number:
                return index
        raise HTTPException(status_code=404, detail="Step not found.")

    @staticmethod
    def _check_expected_version(flow: ChatFlowTemplate, expected_version: int | None) -> None:
        if expected_version is not None and flow.version != expected_version:
            raise HTTPException(status_code=409, detail="Flow version conflict. Refresh the flow and retry.")

    @staticmethod
    def _step_type(step: dict[str, Any]) -> str:
        return str(step.get("step_type") or step.get("type") or "question").strip().lower()

    @staticmethod
    async def _validate_flow_business_template(db: AsyncSession, client: Client, flow: ChatFlowTemplate) -> None:
        template = (await db.execute(select(BusinessTemplate).where(
            BusinessTemplate.id == flow.business_template_id,
            BusinessTemplate.deleted_at.is_(None),
            or_(BusinessTemplate.client_id == client.id, BusinessTemplate.client_id.is_(None)),
        ))).scalar_one_or_none()
        if template is None:
            raise HTTPException(status_code=422, detail="Flow is not attached to an accessible BusinessTemplate.")

    @staticmethod
    async def _validate_step_list(
        db: AsyncSession,
        client_id: str,
        flow: ChatFlowTemplate,
        steps: list[dict[str, Any]],
        *,
        raise_on_error: bool = False,
    ) -> FlowValidationResponse:
        errors: list[FlowValidationIssue] = []
        warnings: list[FlowValidationIssue] = []

        def add_error(code: str, message: str, step: int | None = None, field: str | None = None) -> None:
            errors.append(FlowValidationIssue(code=code, message=message, step_number=step, field=field, severity="error"))

        def add_warning(code: str, message: str, step: int | None = None, field: str | None = None) -> None:
            warnings.append(FlowValidationIssue(code=code, message=message, step_number=step, field=field, severity="warning"))

        normalized = [FlowBuilderService._normalize_step(step, int(step.get("step_number", index + 1) or index + 1)) for index, step in enumerate(copy.deepcopy(steps))]
        numbers = [step["step_number"] for step in normalized]
        if len(numbers) != len(set(numbers)):
            add_error("duplicate_step_numbers", "Step numbers must be unique.")
        if numbers and sorted(numbers) != list(range(1, len(numbers) + 1)):
            add_error("missing_step_numbers", "Step numbers must be sequential starting at 1.")
        if not flow.completion_message or not flow.completion_message.strip():
            add_error("missing_completion_message", "Flow requires a completion message.", field="completion_message")
        if not flow.fallback_message or not flow.fallback_message.strip():
            add_error("missing_fallback_message", "Flow requires a fallback message.", field="fallback_message")

        field_names: set[str] = set()
        result_keys: set[str] = set()
        dynamic_source_keys = set(await DynamicSourceDefinitionService.get_source_keys(db, client_id=client_id))
        for step in normalized:
            step_number = step["step_number"]
            step_type = FlowBuilderService._step_type(step)
            if step_type not in REGISTERED_STEP_TYPES:
                add_error("unsupported_step_type", f"Unsupported step type: {step_type}.", step_number, "step_type")
            elif step_type not in RUNTIME_STEP_TYPES:
                add_warning("runtime_not_supported", f"{step_type} is registered for the builder but not executable by the current runtime.", step_number, "step_type")

            field_name = step.get("field_name")
            if field_name:
                normalized_field = str(field_name).strip().lower()
                if normalized_field in field_names:
                    add_error("duplicate_field_name", f"Duplicate field_name: {field_name}.", step_number, "field_name")
                field_names.add(normalized_field)

            result_key = step.get("retrieval_result_key")
            if result_key:
                normalized_key = str(result_key).strip().lower()
                if normalized_key in result_keys:
                    add_error("duplicate_retrieval_result_key", f"Duplicate retrieval_result_key: {result_key}.", step_number, "retrieval_result_key")
                result_keys.add(normalized_key)

            translations = step.get("question_translations") or {}
            if translations and not isinstance(translations, dict):
                add_error("invalid_translations", "question_translations must be an object.", step_number, "question_translations")
            else:
                invalid_languages = sorted(set(translations) - SUPPORTED_LANGUAGE_SET)
                if invalid_languages:
                    add_error("invalid_translations", f"Unsupported translation languages: {', '.join(invalid_languages)}.", step_number, "question_translations")

            options = step.get("options") or []
            if not isinstance(options, list):
                add_error("invalid_options", "options must be a list.", step_number, "options")
            else:
                option_values = []
                for option in options:
                    if isinstance(option, str):
                        option_values.append(option.strip().lower())
                    elif isinstance(option, dict):
                        raw_value = option.get("value") or option.get("label")
                        if raw_value is not None:
                            option_values.append(str(raw_value).strip().lower())
                    else:
                        add_error("invalid_options", "Each option must be a string or object.", step_number, "options")
                non_empty = [value for value in option_values if value]
                if len(non_empty) != len(set(non_empty)):
                    add_error("invalid_options", "Option values must be unique within a step.", step_number, "options")

            dynamic_source = step.get("dynamic_source")
            if dynamic_source and str(dynamic_source).strip().lower() not in dynamic_source_keys:
                add_error("invalid_dynamic_source", f"Unknown dynamic source: {dynamic_source}.", step_number, "dynamic_source")

            if step_type == "question":
                if not (step.get("question_key") or step.get("question_text") or translations):
                    add_error("empty_question", "Question steps require question text, key, or translations.", step_number)
                if step.get("required") and not field_name:
                    add_error("invalid_required_fields", "Required question steps need field_name.", step_number, "field_name")
            if step_type == "retrieval":
                retrieval_config = step.get("retrieval_config")
                if not isinstance(retrieval_config, dict) or not retrieval_config:
                    add_error("invalid_retrieval_configuration", "Retrieval steps require retrieval_config.", step_number, "retrieval_config")
                if not result_key:
                    add_error("invalid_retrieval_configuration", "Retrieval steps require retrieval_result_key.", step_number, "retrieval_result_key")
            if step_type in {"message", "confirmation"} and not FlowBuilderService._render_step_text(step, "en"):
                add_error("invalid_required_fields", f"{step_type} steps require display text.", step_number)

        response = FlowValidationResponse(valid=not errors, errors=errors, warnings=warnings)
        if raise_on_error and errors:
            raise HTTPException(status_code=422, detail=[issue.model_dump() for issue in errors])
        return response

    @staticmethod
    def _render_step_text(step: dict[str, Any], language: str) -> str | None:
        translations = step.get("question_translations") or {}
        return (
            translations.get(language)
            or translations.get("en")
            or step.get("question_text")
            or step.get("message_text")
            or step.get("message")
            or step.get("confirmation_text")
        )

    @staticmethod
    def _render_options(step: dict[str, Any], language: str) -> list[dict[str, Any]]:
        rendered: list[dict[str, Any]] = []
        for option in step.get("options") or []:
            if isinstance(option, str):
                rendered.append({"label": option, "value": option})
            elif isinstance(option, dict):
                translations = option.get("translations") or {}
                label = translations.get(language) or translations.get("en") or option.get("label") or option.get("value")
                rendered.append({"label": label, "value": option.get("value", label), **{k: v for k, v in option.items() if k not in {"label", "value", "translations"}}})
        return rendered

    @staticmethod
    def _supported_fields(step_type: str) -> list[str]:
        base = ["step_number", "step_type", "metadata"]
        mapping = {
            "question": base + ["field_name", "question_text", "question_translations", "input_type", "required", "options", "dynamic_source"],
            "retrieval": base + ["retrieval_config", "retrieval_result_key", "message_key", "fallback_key"],
            "message": base + ["question_text", "question_translations", "message_key"],
            "confirmation": base + ["question_text", "question_translations", "options", "required"],
        }
        return mapping.get(step_type, base + ["configuration"])

    @staticmethod
    def _validation_rules(step_type: str) -> dict[str, Any]:
        return {
            "requires_runtime_support": step_type in RUNTIME_STEP_TYPES,
            "registered": step_type in REGISTERED_STEP_TYPES,
            "requires_question_text": step_type in {"question", "message", "confirmation"},
            "requires_retrieval_config": step_type == "retrieval",
        }

    @staticmethod
    def _step_icon(step_type: str) -> str:
        return {
            "question": "circle-help", "retrieval": "database", "message": "message-square", "confirmation": "check-circle",
            "api_call": "plug", "webhook": "radio", "delay": "timer", "payment": "credit-card", "appointment": "calendar",
        }.get(step_type, "box")

    @staticmethod
    def _step_color(category: str) -> str:
        return {
            "Core Conversation": "blue",
            "AI": "violet",
            "Logic": "amber",
            "Business": "green",
            "Integration": "orange",
            "Communication": "cyan",
            "UX": "pink",
            "Input": "slate",
        }.get(category, "gray")

    @staticmethod
    async def _next_business_template_name(db: AsyncSession, client_id: str, base_name: str) -> str:
        candidate = f"{base_name} Copy"
        suffix = 2
        while (await db.execute(select(BusinessTemplate.id).where(
            BusinessTemplate.client_id == client_id,
            BusinessTemplate.display_name == candidate,
            BusinessTemplate.deleted_at.is_(None),
        ))).scalar_one_or_none() is not None:
            candidate = f"{base_name} Copy {suffix}"
            suffix += 1
        return candidate

    @staticmethod
    def _business_template_export_dict(template: BusinessTemplate) -> dict[str, Any]:
        return {
            "category": template.category.value,
            "display_name": template.display_name,
            "description": template.description,
            "conversation_mode": template.conversation_mode,
            "quick_actions": copy.deepcopy(template.quick_actions),
            "greeting_message": template.greeting_message,
            "lead_trigger_message": template.lead_trigger_message,
            "post_lead_message": template.post_lead_message,
            "fallback_message": template.fallback_message,
            "qualification_questions": copy.deepcopy(template.qualification_questions),
            "intent_keywords": copy.deepcopy(template.intent_keywords),
            "required_lead_fields": copy.deepcopy(template.required_lead_fields),
            "supported_languages": copy.deepcopy(template.supported_languages),
            "default_system_prompt": template.default_system_prompt,
            "bot_tone": template.bot_tone,
        }

    @staticmethod
    def _flow_export_dict(flow: ChatFlowTemplate) -> dict[str, Any]:
        return {
            "flow_name": flow.flow_name,
            "flow_type": flow.flow_type,
            "display_name": flow.display_name,
            "description": flow.description,
            "trigger_quick_actions": copy.deepcopy(flow.trigger_quick_actions),
            "trigger_intent_types": copy.deepcopy(flow.trigger_intent_types),
            "trigger_keywords": copy.deepcopy(flow.trigger_keywords),
            "greeting_message": flow.greeting_message,
            "completion_message": flow.completion_message,
            "fallback_message": flow.fallback_message,
            "auto_trigger_lead_capture": flow.auto_trigger_lead_capture,
            "required_lead_fields": copy.deepcopy(flow.required_lead_fields),
            "supported_languages": copy.deepcopy(flow.supported_languages),
            "priority": flow.priority,
            "is_active": flow.is_active,
            "is_recommended": flow.is_recommended,
        }

    @staticmethod
    def _business_category_from_value(value: Any) -> BusinessCategory:
        if isinstance(value, BusinessCategory):
            return value
        try:
            return BusinessCategory(str(value))
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=f"Unsupported business category: {value}.") from exc

    @staticmethod
    async def _validate_retrieval_sources(
        db: AsyncSession,
        flow: ChatFlowTemplate,
        steps: list[Any],
    ) -> None:
        source_keys: set[str] = set()
        for step in steps:
            if not isinstance(step, dict):
                continue
            step_type = str(step.get("type") or step.get("step_type") or "question").strip().lower()
            if step_type != "retrieval":
                continue
            source_keys.update(FlowBuilderService._extract_dynamic_source_keys(step))
            for config_key in ("retrieval", "retrieval_config"):
                config = step.get(config_key)
                if isinstance(config, dict):
                    source_keys.update(FlowBuilderService._extract_dynamic_source_keys(config))

        if not source_keys:
            return

        business_template = (
            await db.execute(
                select(BusinessTemplate).where(
                    BusinessTemplate.id == flow.business_template_id,
                    BusinessTemplate.deleted_at.is_(None),
                )
            )
        ).scalar_one_or_none()
        if business_template is None:
            raise HTTPException(status_code=422, detail="Business template is required before publishing.")

        active_source_keys = {
            FlowBuilderService._normalize_source_key(source_key)
            for source_key in (
                await db.execute(
                    select(DynamicSourceDefinition.source_key).where(
                        DynamicSourceDefinition.deleted_at.is_(None),
                        DynamicSourceDefinition.extraction_enabled.is_(True),
                        DynamicSourceDefinition.is_system.is_(True),
                        DynamicSourceDefinition.client_id.is_(None),
                    )
                )
            ).scalars().all()
        }
        category_source_keys = await FlowBuilderService._category_dynamic_source_keys(
            db,
            business_template,
        )
        allowed_source_keys = (
            active_source_keys & category_source_keys
            if category_source_keys
            else active_source_keys
        )
        invalid = sorted(source_keys - allowed_source_keys)
        if invalid:
            raise HTTPException(
                status_code=422,
                detail=f"Invalid retrieval source identifiers: {', '.join(invalid)}.",
            )

    @staticmethod
    async def _category_dynamic_source_keys(
        db: AsyncSession,
        business_template: BusinessTemplate,
    ) -> set[str]:
        system_steps = (
            await db.execute(
                select(ChatFlowTemplate.steps).where(
                    ChatFlowTemplate.business_category == business_template.category,
                    ChatFlowTemplate.client_id.is_(None),
                    ChatFlowTemplate.is_system_template.is_(True),
                    ChatFlowTemplate.deleted_at.is_(None),
                )
            )
        ).scalars().all()
        source_keys: set[str] = set()
        for steps in system_steps:
            for step in steps or []:
                if isinstance(step, dict):
                    source_keys.update(FlowBuilderService._extract_dynamic_source_keys(step))
                    for config_key in ("retrieval", "retrieval_config"):
                        config = step.get(config_key)
                        if isinstance(config, dict):
                            source_keys.update(FlowBuilderService._extract_dynamic_source_keys(config))
        return source_keys

    @staticmethod
    def _extract_dynamic_source_keys(config: dict[str, Any]) -> set[str]:
        source_keys: set[str] = set()
        for key in (
            "dynamic_source",
            "dynamic_source_key",
            "dynamic_sources",
            "dynamic_source_keys",
            "source",
            "source_key",
            "sources",
            "source_keys",
        ):
            value = config.get(key)
            if isinstance(value, str):
                normalized = FlowBuilderService._normalize_source_key(value)
                if normalized:
                    source_keys.add(normalized)
            elif isinstance(value, list):
                for item in value:
                    if isinstance(item, str):
                        normalized = FlowBuilderService._normalize_source_key(item)
                        if normalized:
                            source_keys.add(normalized)
                    elif isinstance(item, dict):
                        source_keys.update(FlowBuilderService._extract_dynamic_source_keys(item))
            elif isinstance(value, dict):
                source_keys.update(FlowBuilderService._extract_dynamic_source_keys(value))
        return source_keys

    @staticmethod
    def _normalize_source_key(source_key: str) -> str:
        return source_key.strip().lower()

    @staticmethod
    async def _commit_or_conflict(db: AsyncSession, conflict_message: str) -> None:
        try:
            await db.commit()
        except IntegrityError as exc:
            await db.rollback()
            logger.warning("flow_builder_integrity_conflict", extra={"error": str(exc)})
            raise HTTPException(status_code=409, detail=conflict_message) from exc
