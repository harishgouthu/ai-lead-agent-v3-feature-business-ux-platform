from __future__ import annotations

import re
from collections import defaultdict

from app.db.models import DynamicSourceDefinition


class StructuredOptionExtractor:
    """
    Extract structured options from document sections.

    Responsibilities
    ----------------
    - Match section titles against aliases
    - Extract candidate option values
    - Normalize values
    - Deduplicate values

    Notes
    -----
    - No database access
    - No SQLAlchemy queries
    - No persistence
    """

    MAX_OPTION_LENGTH = 120

    INVALID_VALUES = {
        "about us",
        "contact us",
        "our vision",
        "our mission",
        "home",
        "welcome",
    }

    BULLET_PATTERNS = (
        r"^\s*[-•●▪◦]\s+(.+)$",
        r"^\s*\d+\.\s+(.+)$",
        r"^\s*[A-Za-z]\)\s+(.+)$",
    )

    @staticmethod
    def _normalize_text(value: str) -> str:
        return " ".join(
            value.strip().split()
        )

    @classmethod
    def _normalize_key(
        cls,
        value: str,
    ) -> str:
        return cls._normalize_text(
            value
        ).lower()

    @classmethod
    def _match_source(
        cls,
        *,
        title: str,
        definition: DynamicSourceDefinition,
    ) -> bool:

        normalized_title = cls._normalize_key(
            title
        )

        aliases = definition.aliases or []

        for alias in aliases:

            normalized_alias = cls._normalize_key(
                alias
            )

            if normalized_title == normalized_alias:
                return True

            if normalized_alias in normalized_title:
                return True

        return False

    @classmethod
    def _is_candidate_value(
        cls,
        value: str,
    ) -> bool:

        normalized = cls._normalize_key(
            value
        )

        if not normalized:
            return False

        if normalized in cls.INVALID_VALUES:
            return False

        if len(value) > cls.MAX_OPTION_LENGTH:
            return False

        # reject long sentences
        if len(value.split()) > 8:
            return False

        return True

    @classmethod
    def _extract_section_values(
        cls,
        content: str,
    ) -> list[str]:

        values: list[str] = []

        for raw_line in content.splitlines():

            line = cls._normalize_text(
                raw_line
            )

            if not line:
                continue

            matched = False

            for pattern in cls.BULLET_PATTERNS:

                match = re.match(
                    pattern,
                    line,
                )

                if not match:
                    continue

                value = cls._normalize_text(
                    match.group(1)
                )

                if cls._is_candidate_value(
                    value
                ):
                    values.append(value)

                matched = True
                break

            if matched:
                continue

            if cls._is_candidate_value(
                line
            ):
                values.append(line)

        return values

    @classmethod
    def extract(
        cls,
        *,
        sections: list[tuple[str, str]],
        source_definitions: list[
            DynamicSourceDefinition
        ],
    ) -> dict[str, list[str]]:
        """
        Returns:

        {
            "departments": [
                "Cardiology",
                "Neurology",
            ]
        }
        """

        extracted = defaultdict(list)

        seen = defaultdict(set)

        active_definitions = sorted(
            [
                d
                for d in source_definitions
                if d.extraction_enabled
            ],
            key=lambda d: d.priority,
        )

        for title, content in sections:

            if not title:
                continue

            for definition in active_definitions:

                if not cls._match_source(
                    title=title,
                    definition=definition,
                ):
                    continue

                values = cls._extract_section_values(
                    content
                )

                for value in values:

                    normalized = cls._normalize_key(
                        value
                    )

                    if (
                        normalized
                        in seen[
                            definition.source_key
                        ]
                    ):
                        continue

                    seen[
                        definition.source_key
                    ].add(normalized)

                    extracted[
                        definition.source_key
                    ].append(value)

        return dict(extracted)