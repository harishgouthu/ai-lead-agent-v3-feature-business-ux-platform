from __future__ import annotations

import asyncio
import logging

from sqlalchemy import select

from app.db.session import AsyncSessionLocal
from app.db.models import (
    BusinessTemplate,
    ChatFlowTemplate,
    BusinessCategory,
)
from copy import deepcopy
from app.seeds.business_templates import BUSINESS_TEMPLATE_SEEDS
from app.seeds.chat_flow_templates import CHAT_FLOW_TEMPLATE_SEEDS
from app.seeds.dynamic_source_definitions import seed_dynamic_source_definitions, sync_dynamic_sources_from_flows
# from app.services.translations.translation_helper import (
#     TranslationHelper,
# )
logger = logging.getLogger(__name__)


async def seed_business_templates(session) -> None:
    logger.info("Seeding business templates...")

    for seed in BUSINESS_TEMPLATE_SEEDS:

        category = BusinessCategory(
            seed["category"]
        )

        result = await session.execute(
            select(BusinessTemplate).where(
                BusinessTemplate.category == category
            )
        )

        template = result.scalar_one_or_none()

        if template:

            logger.info(
                "Updating BusinessTemplate: %s",
                category.value,
            )

            template.display_name = (
                seed["display_name"]
            )

            template.description = (
                seed["description"]
            )

            template.conversation_mode = (
                seed["conversation_mode"]
            )

            # Already contains translations
            template.quick_actions = (
                seed["quick_actions"]
            )

            template.greeting_message = (
                seed["greeting_message"]
            )

            template.lead_trigger_message = (
                seed["lead_trigger_message"]
            )

            template.post_lead_message = (
                seed["post_lead_message"]
            )

            template.fallback_message = (
                seed["fallback_message"]
            )

            template.qualification_questions = (
                seed["qualification_questions"]
            )

            template.intent_keywords = (
                seed["intent_keywords"]
            )

            template.required_lead_fields = (
                seed["required_lead_fields"]
            )

            template.supported_languages = (
                seed["supported_languages"]
            )

            template.default_system_prompt = (
                seed["default_system_prompt"]
            )

            template.bot_tone = (
                seed["bot_tone"]
            )

            template.is_active = (
                seed["is_active"]
            )

        else:

            logger.info(
                "Creating BusinessTemplate: %s",
                category.value,
            )

            session.add(
                BusinessTemplate(
                    category=category,

                    display_name=seed[
                        "display_name"
                    ],

                    description=seed[
                        "description"
                    ],

                    conversation_mode=seed[
                        "conversation_mode"
                    ],

                    quick_actions=seed[
                        "quick_actions"
                    ],

                    greeting_message=seed[
                        "greeting_message"
                    ],

                    lead_trigger_message=seed[
                        "lead_trigger_message"
                    ],

                    post_lead_message=seed[
                        "post_lead_message"
                    ],

                    fallback_message=seed[
                        "fallback_message"
                    ],

                    qualification_questions=seed[
                        "qualification_questions"
                    ],

                    intent_keywords=seed[
                        "intent_keywords"
                    ],

                    required_lead_fields=seed[
                        "required_lead_fields"
                    ],

                    supported_languages=seed[
                        "supported_languages"
                    ],

                    default_system_prompt=seed[
                        "default_system_prompt"
                    ],

                    bot_tone=seed[
                        "bot_tone"
                    ],

                    is_active=seed[
                        "is_active"
                    ],
                )
            )

    await session.flush()
async def seed_chat_flow_templates(
        session,
) -> None:

    logger.info(
        "Seeding chat flow templates..."
    )

    for idx, seed in enumerate(
        CHAT_FLOW_TEMPLATE_SEEDS
    ):

        # ==================================================
        # DEBUGGING
        # ==================================================

        logger.info(
            "Processing flow index=%s type=%s",
            idx,
            type(seed).__name__,
        )

        if not isinstance(seed, dict):

            logger.error(
                "Invalid flow at index=%s",
                idx,
            )

            logger.error(
                "Flow value: %s",
                repr(seed),
            )

            raise TypeError(
                f"Flow at index {idx} is "
                f"{type(seed).__name__}, "
                f"expected dict."
            )

        logger.info(
            "Flow name=%s category=%s",
            seed.get("flow_name"),
            seed.get("business_category"),
        )

        # ==================================================
        # USE SEEDED TRANSLATIONS AS-IS
        # ==================================================

        translated_steps = deepcopy(
            seed["steps"]
        )

        # ==================================================
        # NORMAL PROCESSING
        # ==================================================

        category = BusinessCategory(
            seed["business_category"]
        )

        result = await session.execute(
            select(ChatFlowTemplate).where(
                ChatFlowTemplate.client_id.is_(None),
                ChatFlowTemplate.business_category
                == category,
                ChatFlowTemplate.flow_name
                == seed["flow_name"],
                ChatFlowTemplate
                .is_system_template
                .is_(True),
            )
        )

        flow = result.scalar_one_or_none()

        if flow:

            logger.info(
                "Updating ChatFlowTemplate: %s",
                seed["flow_name"],
            )

            flow.flow_name = (
                seed["flow_name"]
            )

            flow.flow_type = (
                seed["flow_type"]
            )

            flow.version = (
                seed["version"]
            )

            flow.display_name = (
                seed["display_name"]
            )

            flow.description = (
                seed["description"]
            )

            flow.trigger_quick_actions = (
                seed["trigger_quick_actions"]
            )

            flow.trigger_intent_types = (
                seed["trigger_intent_types"]
            )

            flow.trigger_keywords = (
                seed["trigger_keywords"]
            )

            flow.steps = translated_steps

            flow.total_steps = len(
                translated_steps
            )

            flow.greeting_message = (
                seed["greeting_message"]
            )

            flow.completion_message = (
                seed["completion_message"]
            )

            flow.fallback_message = (
                seed["fallback_message"]
            )

            flow.auto_trigger_lead_capture = (
                seed["auto_trigger_lead_capture"]
            )

            flow.required_lead_fields = (
                seed["required_lead_fields"]
            )

            flow.supported_languages = (
                seed["supported_languages"]
            )

            flow.priority = (
                seed["priority"]
            )

            flow.is_active = (
                seed["is_active"]
            )

            flow.is_recommended = (
                seed["is_recommended"]
            )

        else:

            logger.info(
                "Creating ChatFlowTemplate: %s",
                seed["flow_name"],
            )

            session.add(
                ChatFlowTemplate(
                    client_id=None,

                    business_category=category,

                    flow_name=seed[
                        "flow_name"
                    ],

                    flow_type=seed[
                        "flow_type"
                    ],

                    version=seed[
                        "version"
                    ],

                    display_name=seed[
                        "display_name"
                    ],

                    description=seed[
                        "description"
                    ],

                    trigger_quick_actions=seed[
                        "trigger_quick_actions"
                    ],

                    trigger_intent_types=seed[
                        "trigger_intent_types"
                    ],

                    trigger_keywords=seed[
                        "trigger_keywords"
                    ],

                    steps=translated_steps,

                    total_steps=len(
                        translated_steps
                    ),

                    greeting_message=seed[
                        "greeting_message"
                    ],

                    completion_message=seed[
                        "completion_message"
                    ],

                    fallback_message=seed[
                        "fallback_message"
                    ],

                    auto_trigger_lead_capture=seed[
                        "auto_trigger_lead_capture"
                    ],

                    required_lead_fields=seed[
                        "required_lead_fields"
                    ],

                    supported_languages=seed[
                        "supported_languages"
                    ],

                    priority=seed[
                        "priority"
                    ],

                    is_active=seed[
                        "is_active"
                    ],

                    is_recommended=seed[
                        "is_recommended"
                    ],

                    is_system_template=True,
                )
            )

    await session.flush()

# ============================================================================
# MAIN
# ============================================================================

async def run_seeds() -> None:
    async with AsyncSessionLocal() as session:

        try:
            await seed_dynamic_source_definitions(session)
            await seed_business_templates(session)
            await seed_chat_flow_templates(session)
            await sync_dynamic_sources_from_flows(session)

            await session.commit()

            logger.info(
                "Seeding completed successfully."
            )

        except Exception:
            await session.rollback()

            logger.exception(
                "Seeding failed."
            )

            raise


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)

    asyncio.run(run_seeds())