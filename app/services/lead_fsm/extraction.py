from __future__ import annotations

import re
from typing import Any

from app.services.lead_fsm.models import LeadExtractionResult


class LeadExtractionEngine:
    INVALID_FIRST_WORDS = {
        "give", "contact", "details", "phone", "pricing", "services", "email", "address",
        "call", "what", "who", "tell", "explain",
    }

    INVALID_NAME_PATTERNS = [
        r"^what is\s+", r"^who is\s+", r"^tell me about\s+", r"^about\s+", r"^explain\s+",
        r"^price", r"^pricing", r"^services", r"^contact",
    ]

    def extract_phone(self, raw_message: str, normalize_phone) -> str | None:

        m = re.search(
            r"(?:\+?\d[\d\s\-]{8,14}\d)",
            raw_message or "",
        )

        if not m:
            return None

        return m.group().strip()

    def extract_name(
            self,
            raw_message: str,
            normalize_phone,
    ) -> str | None:

        raw = str(raw_message or "").strip()

        if not raw:
            return None

        # ---------------------------------------------------------
        # EXPLICIT NAME PATTERNS
        # Example:
        #   my name is hareesh
        # ---------------------------------------------------------

        name_match = re.search(
            r"\b(?:my name is|i am|this is|naa peru|mera naam|en peyar|nanna hesaru)\s+([A-Za-z][A-Za-z' -]{0,48})\b",
            raw,
            flags=re.IGNORECASE,
        )

        if name_match:

            extracted_name = (
                name_match.group(1)
                .strip(" .,!?")
            )

            normalized_extracted = (
                extracted_name.casefold()
            )

            invalid_trigger_names = {
                "call me",
                "contact me",
                "callback",
                "call back",
            }

            if (
                    normalized_extracted
                    not in invalid_trigger_names
                    and self._is_valid_name_candidate(
                extracted_name
            )
            ):
                return extracted_name.title()

            return None

        words = raw.split()

        # ---------------------------------------------------------
        # NAME + PHONE COMBO
        # Example:
        #   hareesh 9912897433
        # ---------------------------------------------------------

        if (
                len(words) == 2
                and any(
            char.isdigit()
            for char in raw
        )
        ):

            possible_name = (
                words[0].strip()
            )

            normalized_possible = (
                possible_name.casefold()
            )

            invalid_trigger_names = {
                "call me",
                "contact me",
                "callback",
                "call back",
            }

            if (
                    len(possible_name) > 2
                    and possible_name.isalpha()
                    and normalized_possible
                    not in self.INVALID_FIRST_WORDS
                    and normalized_possible
                    not in invalid_trigger_names
                    and self._is_valid_name_candidate(
                possible_name
            )
                    and not normalize_phone(
                possible_name
            )
            ):
                return possible_name.title()

        # ---------------------------------------------------------
        # PURE NAME FALLBACK
        # Example:
        #   hareesh
        #   harish gouthu
        # ---------------------------------------------------------

        normalized_raw = (
            raw.strip().casefold()
        )

        invalid_single_values = {
            "hi",
            "hello",
            "hey",
            "call me",
            "contact me",
            "callback",
            "call back",
            "pricing",
            "services",
            "details",
            "yes",
            "no",
            "ok",
            "okay",
        }

        if (
                1 <= len(words) <= 3
                and raw.replace(
            " ",
            "",
        ).isalpha()
                and normalized_raw
                not in invalid_single_values
                and normalized_raw
                not in self.INVALID_FIRST_WORDS
                and self._is_valid_name_candidate(
            raw
        )
        ):
            return raw.title()

        return None

    def extract_email(self, raw_message: str) -> str | None:
        m = re.search(r"\b[\w.%-]+@[\w.-]+\.[A-Za-z]{2,}\b", raw_message or "")
        return m.group(0) if m else None

    def extract_location(self, raw_message: str) -> str | None:
        m = re.search(r"(?:in|at|near)\s+([a-zA-Z ]{2,40})", raw_message or "")
        return m.group(1).strip() if m else None

    def extract_budget(self, raw_message: str) -> str | None:
        m = re.search(r"(?:budget|under|within|between)\s*[:\-]?\s*([\d,]+(?:\.\d+)?(?:\s*(?:k|lakh|lac|cr|crore|m))?)", (raw_message or "").lower())
        return m.group(1).strip() if m else None

    def extract_requirements(
            self,
            raw_message: str,
            intent: str,
            looks_like_requirement,
    ) -> str | None:

        cleaned = str(raw_message or "").strip()

        if not cleaned:
            return None

        lowered = cleaned.casefold()

        # ---------------------------------------------------------
        # reject short conversational replies
        # ---------------------------------------------------------

        if len(cleaned.split()) <= 2:
            return None

        # ---------------------------------------------------------
        # reject phone-heavy messages
        # ---------------------------------------------------------

        if re.search(r"\d{10}", cleaned):
            return None

        # ---------------------------------------------------------
        # reject invalid conversational phrases
        # ---------------------------------------------------------

        invalid_requirement_phrases = {
            "call me",
            "contact me",
            "reach me",
            "callback",
            "call back",
            "hi",
            "hello",
            "hey",
            "okay",
            "ok",
            "yes",
            "no",
            "pricing",
            "services",
        }

        if lowered in invalid_requirement_phrases:
            return None

        # ---------------------------------------------------------
        # valid requirement detection
        # ---------------------------------------------------------

        if (
                (
                        intent in {
                    "product_inquiry",
                    "pricing",
                }
                        or looks_like_requirement(cleaned)
                )
                and len(cleaned.split()) >= 3
        ):
            return cleaned

        return None

    def extract_entities(self, raw_message: str, intent: str, normalize_phone, looks_like_requirement) -> LeadExtractionResult:
        result = LeadExtractionResult()
        result.phone = self.extract_phone(raw_message, normalize_phone)
        result.name = self.extract_name(raw_message, normalize_phone)
        result.email = self.extract_email(raw_message)
        result.location = self.extract_location(raw_message)
        result.budget = self.extract_budget(raw_message)
        result.requirements = self.extract_requirements(raw_message, intent, looks_like_requirement)
        result.entities = {
            "name": result.name,
            "phone": result.phone,
            "email": result.email,
            "location": result.location,
            "budget": result.budget,
            "requirement": result.requirements,
        }
        return result

    def _is_valid_name_candidate(
            self,
            value: str,
    ) -> bool:

        val = value.lower().strip()

        INVALID_NAME_PHRASES = {
            "call me",
            "contact me",
            "reach me",
            "callback",
            "call back",
            "hello",
            "hi",
            "hey",
            "pricing",
            "services",
            "details",
            "information",
            "demo",
            "tell me",
            "continue",
            "okay",
            "ok",
            "yes",
            "no",
            "hmm",
            "myself",
            "its me",
            "it's me",
            "unknown",
        }

        # ---------------------------------------------------------
        # INVALID STATIC PHRASES
        # ---------------------------------------------------------

        if val in INVALID_NAME_PHRASES:
            return False

        # ---------------------------------------------------------
        # INVALID PATTERN MATCHES
        # ---------------------------------------------------------

        if any(
                re.search(p, val)
                for p in self.INVALID_NAME_PATTERNS
        ):
            return False

        # ---------------------------------------------------------
        # DIGIT SAFETY
        # ---------------------------------------------------------

        if any(
                char.isdigit()
                for char in val
        ):
            return False

        # ---------------------------------------------------------
        # TOO MANY WORDS
        # ---------------------------------------------------------

        if len(val.split()) > 4:
            return False

        # ---------------------------------------------------------
        # VERY SHORT INVALIDS
        # ---------------------------------------------------------

        if len(val.strip()) < 2:
            return False

        return True
