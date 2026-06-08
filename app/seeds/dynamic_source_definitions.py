from __future__ import annotations

import logging

from sqlalchemy import select

from app.db.models import DynamicSourceDefinition
from app.seeds.chat_flow_templates import CHAT_FLOW_TEMPLATE_SEEDS

logger = logging.getLogger(__name__)


DYNAMIC_SOURCE_DEFINITION_SEEDS = [
    {
        "source_key": "departments",
        "display_name": "Departments",
        "aliases": [
            "Departments",
            "Medical Departments",
            "Specialties",
        ],
        "is_system": True,
        "priority": 100,
    },
    {
        "source_key": "courses",
        "display_name": "Courses",
        "aliases": [
            "Courses",
            "Programs",
            "Available Courses",
        ],
        "is_system": True,
        "priority": 100,
    },
    {
        "source_key": "projects",
        "display_name": "Projects",
        "aliases": [
            "Projects",
            "Property Projects",
            "Communities",
        ],
        "is_system": True,
        "priority": 100,
    },
    {
        "source_key": "property_types",
        "display_name": "Property Types",
        "aliases": [
            "Property Types",
            "Properties",
            "Property Categories",
        ],
        "is_system": True,
        "priority": 100,
    },
    {
        "source_key": "locations",
        "display_name": "Locations",
        "aliases": [
            "Locations",
            "Areas",
            "Project Locations",
        ],
        "is_system": True,
        "priority": 100,
    },
    {
        "source_key": "banks",
        "display_name": "Banks",
        "aliases": [
            "Banks",
            "Loan Providers",
            "Finance Partners",
        ],
        "is_system": True,
        "priority": 100,
    },
    {
        "source_key": "health_packages",
        "display_name": "Health Packages",
        "aliases": [
            "Health Packages",
            "Health Checkups",
            "Wellness Packages",
        ],
        "is_system": True,
        "priority": 100,
    },
    {
        "source_key": "insurance_providers",
        "display_name": "Insurance Providers",
        "aliases": [
            "Insurance Providers",
            "Insurance Companies",
            "Health Insurance",
        ],
        "is_system": True,
        "priority": 100,
    },
]


async def seed_dynamic_source_definitions(
    session,
) -> None:
    """
    Seed system dynamic source definitions.

    Idempotent:
    - Updates existing system definitions
    - Restores soft-deleted definitions
    - Creates missing definitions
    """

    logger.info(
        "Seeding dynamic source definitions..."
    )

    for seed in DYNAMIC_SOURCE_DEFINITION_SEEDS:

        result = await session.execute(
            select(DynamicSourceDefinition)
            .where(
                DynamicSourceDefinition.client_id.is_(None),
                DynamicSourceDefinition.source_key
                == seed["source_key"],
                DynamicSourceDefinition.is_system.is_(True),
            )
        )

        definition = result.scalar_one_or_none()

        if definition:

            logger.info(
                "Updating DynamicSourceDefinition: %s",
                seed["source_key"],
            )

            definition.display_name = (
                seed["display_name"]
            )

            definition.aliases = (
                seed["aliases"]
            )

            definition.priority = (
                seed["priority"]
            )

            definition.extraction_enabled = True

            definition.is_system = True

            # revive soft deleted records
            definition.deleted_at = None

        else:

            logger.info(
                "Creating DynamicSourceDefinition: %s",
                seed["source_key"],
            )

            session.add(
                DynamicSourceDefinition(
                    client_id=None,
                    source_key=seed["source_key"],
                    display_name=seed["display_name"],
                    aliases=seed["aliases"],
                    extraction_enabled=True,
                    is_system=True,
                    priority=seed["priority"],
                )
            )

    await session.flush()


async def sync_dynamic_sources_from_flows(
        session,
) -> None:
    """
    Ensure every dynamic_source used by
    system flow templates exists in
    DynamicSourceDefinition.

    Purpose
    -------
    Prevent missing source definition errors
    when developers add new flow steps but
    forget to update dynamic source seeds.

    Notes
    -----
    - Creates missing system definitions
    - Restores soft-deleted definitions
    - Never creates duplicates
    - Never overwrites aliases/display_name
      managed by seed_dynamic_source_definitions()
    """

    discovered_sources: set[str] = set()

    # --------------------------------------------------
    # Discover dynamic sources from flow templates
    # --------------------------------------------------

    for flow in CHAT_FLOW_TEMPLATE_SEEDS:

        for step in flow.get(
                "steps",
                [],
        ):

            source_key = (
                    step.get(
                        "dynamic_source"
                    )
                    or ""
            ).strip().lower()

            if not source_key:
                continue

            if len(source_key) > 100:
                continue

            discovered_sources.add(
                source_key
            )

    # --------------------------------------------------
    # Ensure definition exists
    # --------------------------------------------------

    for source_key in sorted(
            discovered_sources
    ):

        result = await session.execute(
            select(
                DynamicSourceDefinition
            ).where(
                DynamicSourceDefinition.client_id.is_(None),
                DynamicSourceDefinition.source_key
                == source_key,
                DynamicSourceDefinition.is_system.is_(True),
            )
        )

        definition = (
            result.scalar_one_or_none()
        )

        # --------------------------------------------------
        # Existing definition
        # --------------------------------------------------

        if definition:
            # revive soft-deleted definitions

            definition.deleted_at = None
            definition.extraction_enabled = True
            definition.is_system = True

            continue

        # --------------------------------------------------
        # Create missing definition
        # --------------------------------------------------

        session.add(
            DynamicSourceDefinition(
                client_id=None,
                source_key=source_key,

                display_name=(
                    source_key
                    .replace("_", " ")
                    .title()
                ),

                aliases=[
                    source_key
                    .replace("_", " ")
                    .title()
                ],

                extraction_enabled=True,
                is_system=True,
                priority=100,
            )
        )

    await session.flush()
