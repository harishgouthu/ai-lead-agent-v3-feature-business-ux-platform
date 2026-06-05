from __future__ import annotations

from sqlalchemy import or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import DynamicSourceDefinition


class DynamicSourceDefinitionService:
    """
    Dynamic source definition service.

    Responsibilities
    ----------------
    - Load active dynamic source definitions
    - Resolve client overrides
    - Provide extractor configuration
    - Provide available source keys

    Notes
    -----
    - Read-only service
    - No commits
    - No extraction logic
    - No ingestion logic
    """

    @staticmethod
    def _normalize_source_key(
        source_key: str,
    ) -> str:
        return source_key.strip().lower()

    @classmethod
    async def get_active_definitions(
        cls,
        db: AsyncSession,
        *,
        client_id: str,
    ) -> list[DynamicSourceDefinition]:
        """
        Returns active definitions.

        Resolution order:
        1. System definitions
        2. Client definitions override system definitions
        """

        stmt = (
            select(DynamicSourceDefinition)
            .where(
                DynamicSourceDefinition.deleted_at.is_(None),
                DynamicSourceDefinition.extraction_enabled.is_(True),
                or_(
                    DynamicSourceDefinition.is_system.is_(True),
                    DynamicSourceDefinition.client_id == client_id,
                ),
            )
            .order_by(
                DynamicSourceDefinition.priority.asc(),
                DynamicSourceDefinition.source_key.asc(),
            )
        )

        result = await db.execute(stmt)

        definitions = result.scalars().all()

        resolved: dict[
            str,
            DynamicSourceDefinition,
        ] = {}

        # System definitions first
        for definition in definitions:

            if not definition.is_system:
                continue

            key = cls._normalize_source_key(
                definition.source_key
            )

            resolved[key] = definition

        # Client definitions override
        for definition in definitions:

            if definition.client_id != client_id:
                continue

            key = cls._normalize_source_key(
                definition.source_key
            )

            resolved[key] = definition

        return sorted(
            resolved.values(),
            key=lambda d: (
                d.priority,
                cls._normalize_source_key(
                    d.source_key
                ),
            ),
        )

    @classmethod
    async def get_definition(
        cls,
        db: AsyncSession,
        *,
        client_id: str,
        source_key: str,
    ) -> DynamicSourceDefinition | None:
        """
        Resolve a single source definition.

        Client definition overrides
        system definition.
        """

        normalized_source_key = (
            cls._normalize_source_key(
                source_key
            )
        )

        definitions = (
            await cls.get_active_definitions(
                db=db,
                client_id=client_id,
            )
        )

        for definition in definitions:

            if (
                cls._normalize_source_key(
                    definition.source_key
                )
                == normalized_source_key
            ):
                return definition

        return None

    @classmethod
    async def get_source_keys(
        cls,
        db: AsyncSession,
        *,
        client_id: str,
    ) -> list[str]:
        """
        Returns all active source keys.

        Example
        -------
        [
            "departments",
            "courses",
            "branches",
        ]
        """

        definitions = (
            await cls.get_active_definitions(
                db=db,
                client_id=client_id,
            )
        )

        return sorted(
            {
                cls._normalize_source_key(
                    definition.source_key
                )
                for definition in definitions
            }
        )