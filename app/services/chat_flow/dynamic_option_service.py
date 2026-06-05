from __future__ import annotations

from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession
from app.services.chat_flow.exceptions import (
    DynamicOptionResolutionError,
    DynamicOptionSourceError,
)
from app.services.structured_option_service import StructuredOptionService


class DynamicOptionService:
    """
    Dynamic option provider for guided flows.

    Purpose:
    --------
    Resolve runtime options for flow steps that use:

        {
            "dynamic_source": "courses"
        }

    or

        {
            "dynamic_source": "property_types"
        }

    or any future business-specific source.

    IMPORTANT:
    ----------
    This service must remain BUSINESS AGNOSTIC.

    Never hardcode:

        departments
        courses
        property_types
        brands
        doctors

    etc.

    The flow template defines the source key.
    The metadata layer provides the values.
    """

    @staticmethod
    async def get_options(
            db: AsyncSession,
            *,
            client_id: str,
            source_key: str,
            context: dict[str, Any] | None = None,
    ) -> list[str]:

        if not source_key:
            raise DynamicOptionSourceError(
                "Dynamic source key is missing."
            )

        try:

            source_key = (
                source_key.strip().lower()
            )

            return await StructuredOptionService.get_options(
                db=db,
                client_id=client_id,
                source_key=source_key,
            )

        except DynamicOptionSourceError:
            raise

        except Exception as exc:
            raise DynamicOptionResolutionError(
                f"Failed to resolve dynamic source '{source_key}'."
            ) from exc

    @staticmethod
    async def has_options(
        db: AsyncSession,
        *,
        client_id: str,
        source_key: str,
    ) -> bool:
        """
        Returns True if source contains options.
        """

        options = await DynamicOptionService.get_options(
            db=db,
            client_id=client_id,
            source_key=source_key,
        )

        return bool(options)