from __future__ import annotations
import logging

logger = logging.getLogger(__name__)
from dataclasses import dataclass

from sqlalchemy import or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import (
    ChatFlowTemplate,
    Client,
)


@dataclass(slots=True)
class FlowResolutionResult:
    """
    Result returned by FlowResolver.

    match_type:
        quick_action
        keyword
        intent
        None
    """

    flow: ChatFlowTemplate | None
    match_type: str | None
    confidence: float


class FlowResolver:
    """
    Resolves the best matching guided flow.

    Matching order:

    1. Quick Action
    2. Keyword
    3. Intent
    4. No Match

    Notes:
    - Resolver DOES NOT create flow sessions.
    - Resolver DOES NOT advance steps.
    - Resolver DOES NOT save answers.
    - Resolver only selects the best flow.
    """

    # ------------------------------------------------------------------
    # Normalization
    # ------------------------------------------------------------------

    @staticmethod
    def normalize(value: str | None) -> str:
        if not value:
            return ""

        return value.strip().lower()

    # ------------------------------------------------------------------
    # Candidate Flows
    # ------------------------------------------------------------------

    @staticmethod
    async def get_candidate_flows(
        db: AsyncSession,
        client: Client,
    ) -> list[ChatFlowTemplate]:
        """
        Load active flows for the client's category.

        Includes:
        - Tenant flows
        - System flows

        Ordered so tenant flows win over system flows.
        """

        stmt = (
            select(ChatFlowTemplate)
            .where(
                ChatFlowTemplate.business_category
                == client.business_category,
                ChatFlowTemplate.is_active.is_(True),
                or_(
                    ChatFlowTemplate.client_id == client.id,
                    ChatFlowTemplate.client_id.is_(None),
                ),
            )
            .order_by(
                ChatFlowTemplate.priority.asc(),
            )
        )

        result = await db.execute(stmt)

        flows = list(result.scalars().all())

        tenant_flows = [
            flow
            for flow in flows
            if flow.client_id == client.id
        ]

        system_flows = [
            flow
            for flow in flows
            if flow.client_id is None
        ]

        return tenant_flows + system_flows

    # ------------------------------------------------------------------
    # Quick Action Match
    # ------------------------------------------------------------------

    @classmethod
    async def resolve_by_quick_action(
            cls,
            flows: list[ChatFlowTemplate],
            quick_action: str,
    ) -> FlowResolutionResult | None:
        normalized_action = cls.normalize(quick_action)

        for flow in flows:
            actions = [
                cls.normalize(action)
                for action in (flow.trigger_quick_actions or [])
            ]

            if normalized_action in actions:
                logger.warning(
                    "FLOW_MATCHED",
                    extra={
                        "flow_name": flow.flow_name,
                        "match_type": "quick_action",
                        "matched_action": quick_action,
                    },
                )

                return FlowResolutionResult(
                    flow=flow,
                    match_type="quick_action",
                    confidence=1.0,
                )

        return None

    # ------------------------------------------------------------------
    # Keyword Match
    # ------------------------------------------------------------------

    @classmethod
    async def resolve_by_keywords(
            cls,
            flows: list[ChatFlowTemplate],
            message: str,
    ) -> FlowResolutionResult | None:
        normalized_message = cls.normalize(message)

        best_flow: ChatFlowTemplate | None = None
        best_score = 0
        best_keyword_count = 1

        for flow in flows:
            keywords = [
                cls.normalize(keyword)
                for keyword in (flow.trigger_keywords or [])
            ]

            score = sum(
                1
                for keyword in keywords
                if keyword and keyword in normalized_message
            )

            if score > best_score:
                best_score = score
                best_flow = flow
                best_keyword_count = max(len(keywords), 1)

        if not best_flow or best_score == 0:
            return None
        logger.warning(
            "FLOW_MATCHED",
            extra={
                "flow_name": best_flow.flow_name,
                "match_type": "keyword",
                "score": best_score,
                "user_message": message,
            },
        )
        return FlowResolutionResult(
            flow=best_flow,
            match_type="keyword",
            confidence=min(
                best_score / best_keyword_count,
                1.0,
            ),
        )

    # ------------------------------------------------------------------
    # Intent Match
    # ------------------------------------------------------------------

    @classmethod
    async def resolve_by_intent(
            cls,
            flows: list[ChatFlowTemplate],
            intent_type: str,
    ) -> FlowResolutionResult | None:
        normalized_intent = cls.normalize(intent_type)

        for flow in flows:
            intents = [
                cls.normalize(intent)
                for intent in (flow.trigger_intent_types or [])
            ]

            if normalized_intent in intents:
                logger.warning(
                    "FLOW_MATCHED",
                    extra={
                        "flow_name": flow.flow_name,
                        "match_type": "intent",
                        "matched_intent": intent_type,
                    },
                )
                return FlowResolutionResult(
                    flow=flow,
                    match_type="intent",
                    confidence=0.8,
                )

        return None

    # ------------------------------------------------------------------
    # Main Resolver
    # ------------------------------------------------------------------

    @classmethod
    async def resolve_flow(
            cls,
            db: AsyncSession,
            client: Client,
            message: str,
            quick_action: str | None = None,
            intent_type: str | None = None,
    ) -> FlowResolutionResult:
        """
        Resolve the best matching flow.

        Priority:
        1. Quick Action
        2. Intent
        3. Keyword
        4. No Match
        """

        flows = await cls.get_candidate_flows(
            db=db,
            client=client,
        )
        logger.warning(
            "FLOW_RESOLVER_DEBUG",
            extra={
                "user_message": message,
                "quick_action": quick_action,
                "intent_type": intent_type,
                "flow_count": len(flows),
                "business_category": client.business_category,
            },
        )
        for flow in flows:
            logger.warning(
                "FLOW_CANDIDATE",
                extra={
                    "flow_name": flow.flow_name,
                    "trigger_keywords": flow.trigger_keywords,
                    "trigger_intent_types": flow.trigger_intent_types,
                    "trigger_quick_actions": flow.trigger_quick_actions,
                },
            )
        if not flows:
            return FlowResolutionResult(
                flow=None,
                match_type=None,
                confidence=0.0,
            )

        # --------------------------------------------------------------
        # 1. Quick Action
        # --------------------------------------------------------------

        if quick_action:
            result = await cls.resolve_by_quick_action(
                flows=flows,
                quick_action=quick_action,
            )

            if result:
                return result

        # --------------------------------------------------------------
        # 3. Keyword
        # --------------------------------------------------------------

        if message:
            result = await cls.resolve_by_keywords(
                flows=flows,
                message=message,
            )

            if result:
                return result

        # --------------------------------------------------------------
        # 2. Intent
        # --------------------------------------------------------------

        if intent_type:
            result = await cls.resolve_by_intent(
                flows=flows,
                intent_type=intent_type,
            )

            if result:
                return result

        # --------------------------------------------------------------
        # No Match
        # --------------------------------------------------------------
        logger.warning(
            "FLOW_NO_MATCH",
            extra={
                "user_message": message,
                "intent_type": intent_type,
                "quick_action": quick_action,
            },
        )
        return FlowResolutionResult(
            flow=None,
            match_type=None,
            confidence=0.0,
        )