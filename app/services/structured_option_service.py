from __future__ import annotations

from datetime import datetime, timezone

from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import (
    ClientStructuredOption,
)


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


class StructuredOptionService:
    """
    Service responsible for managing structured options
    extracted from client documents.

    Responsibilities
    ----------------
    - Create structured options
    - Replace document options
    - Deactivate document options
    - Retrieve dynamic source options

    Notes
    -----
    - No commits
    - No ingestion logic
    - No extraction logic
    - Caller owns transaction
    """

    @staticmethod
    def _normalize_value(value: str) -> str:
        """
        Normalize extracted values for uniqueness.

        Examples
        --------
        Cardiology
        CARDIOLOGY
         cardiology

        -> cardiology
        """

        return " ".join(
            value.strip().lower().split()
        )

    @staticmethod
    def _normalize_source_key(
        source_key: str,
    ) -> str:
        """
        Normalize dynamic source keys.

        Examples
        --------
        Departments
        departments

        -> departments
        """

        return source_key.strip().lower()

    @classmethod
    async def create_options(
            cls,
            db: AsyncSession,
            *,
            client_id: str,
            document_id: int,
            document_version: int,
            extracted_options: dict[str, list[str]],
            confidence_score: float | None = None,
    ) -> int:
        """
        Persist extracted structured options.
        """

        created_count = 0

        # -----------------------------------------
        # Load existing active options once
        # -----------------------------------------

        existing_stmt = (
            select(
                ClientStructuredOption.source_key,
                ClientStructuredOption.normalized_value,
            )
            .where(
                ClientStructuredOption.client_id
                == client_id,
                ClientStructuredOption.deleted_at.is_(
                    None
                ),
            )
        )

        result = await db.execute(existing_stmt)

        existing_options = {
            (
                source_key,
                normalized_value,
            )
            for source_key, normalized_value
            in result.all()
        }

        for source_key, values in extracted_options.items():

            source_key = cls._normalize_source_key(
                source_key
            )

            if not source_key:
                continue

            if not values:
                continue

            seen_normalized: set[str] = set()

            for value in values:

                value = (value or "").strip()

                if not value:
                    continue

                normalized_value = cls._normalize_value(
                    value
                )

                if not normalized_value:
                    continue

                # -----------------------------------------
                # Deduplicate within current extraction
                # -----------------------------------------

                if normalized_value in seen_normalized:
                    continue

                seen_normalized.add(
                    normalized_value
                )

                # -----------------------------------------
                # Skip already-existing active option
                # -----------------------------------------

                option_key = (
                    source_key,
                    normalized_value,
                )

                if option_key in existing_options:
                    continue

                option = ClientStructuredOption(
                    client_id=client_id,
                    source_key=source_key,
                    option_value=value,
                    normalized_value=normalized_value,
                    confidence_score=confidence_score,
                    source_document_id=document_id,
                    document_version=document_version,
                    is_active=True,
                )

                db.add(option)

                existing_options.add(
                    option_key
                )

                created_count += 1

        if created_count:
            await db.flush()

        return created_count

    @staticmethod
    async def deactivate_document_options(
        db: AsyncSession,
        *,
        document_id: int,
    ) -> int:
        """
        Soft-delete all active options
        associated with a document.

        Used by:
        - Replace
        - Retry
        """

        now = utcnow()

        stmt = (
            update(ClientStructuredOption)
            .where(
                ClientStructuredOption.source_document_id
                == document_id,
                ClientStructuredOption.deleted_at.is_(
                    None
                ),
            )
            .values(
                is_active=False,
                deleted_at=now,
                updated_at=now,
            )
        )

        result = await db.execute(stmt)

        return result.rowcount or 0

    @classmethod
    async def replace_document_options(
        cls,
        db: AsyncSession,
        *,
        client_id: str,
        document_id: int,
        document_version: int,
        extracted_options: dict[str, list[str]],
        confidence_score: float | None = None,
    ) -> int:
        """
        Replace all options associated
        with a document.

        Workflow
        --------
        deactivate old
            ↓
        insert new
        """

        await cls.deactivate_document_options(
            db=db,
            document_id=document_id,
        )

        return await cls.create_options(
            db=db,
            client_id=client_id,
            document_id=document_id,
            document_version=document_version,
            extracted_options=extracted_options,
            confidence_score=confidence_score,
        )

    @staticmethod
    async def get_options(
        db: AsyncSession,
        *,
        client_id: str,
        source_key: str,
    ) -> list[str]:
        """
        Retrieve active options
        for a dynamic source.
        """

        source_key = StructuredOptionService._normalize_source_key(
            source_key
        )

        stmt = (
            select(
                ClientStructuredOption.option_value
            )
            .where(
                ClientStructuredOption.client_id
                == client_id,
                ClientStructuredOption.source_key
                == source_key,
                ClientStructuredOption.is_active.is_(
                    True
                ),
                ClientStructuredOption.deleted_at.is_(
                    None
                ),
            )
            .order_by(
                ClientStructuredOption.option_value.asc()
            )
        )

        result = await db.execute(stmt)

        return list(
            result.scalars().all()
        )

    @staticmethod
    async def get_all_sources(
        db: AsyncSession,
        *,
        client_id: str,
    ) -> dict[str, list[str]]:
        """
        Returns all active options
        grouped by source key.
        """

        stmt = (
            select(ClientStructuredOption)
            .where(
                ClientStructuredOption.client_id
                == client_id,
                ClientStructuredOption.is_active.is_(
                    True
                ),
                ClientStructuredOption.deleted_at.is_(
                    None
                ),
            )
            .order_by(
                ClientStructuredOption.source_key.asc(),
                ClientStructuredOption.option_value.asc(),
            )
        )

        result = await db.execute(stmt)

        rows = result.scalars().all()

        grouped: dict[str, list[str]] = {}

        for row in rows:

            grouped.setdefault(
                row.source_key,
                [],
            ).append(
                row.option_value
            )

        return grouped

    @staticmethod
    async def get_source_keys(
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
        ]
        """

        stmt = (
            select(
                ClientStructuredOption.source_key
            )
            .where(
                ClientStructuredOption.client_id
                == client_id,
                ClientStructuredOption.is_active.is_(
                    True
                ),
                ClientStructuredOption.deleted_at.is_(
                    None
                ),
            )
            .distinct()
            .order_by(
                ClientStructuredOption.source_key.asc()
            )
        )

        result = await db.execute(stmt)

        return list(
            result.scalars().all()
        )