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
        m = re.search(r"(?:\+?\d[\d\s\-]{8,14}\d)", raw_message or "")
        return normalize_phone(m.group()) if m else None

    def extract_name(self, raw_message: str, normalize_phone) -> str | None:
        raw = str(raw_message or "")
        name_match = re.search(
            r"\b(?:my name is|i am|this is|naa peru|mera naam|en peyar|nanna hesaru)\s+([A-Za-z][A-Za-z' -]{0,48})\b",
            raw,
            flags=re.IGNORECASE,
        )
        if name_match:
            extracted_name = name_match.group(1).strip(" .,!?")
            if self._is_valid_name_candidate(extracted_name):
                return extracted_name.title()
            return None

        words = raw.split()
        if len(words) <= 2 and any(char.isdigit() for char in raw):
            possible_name = words[0]
            if (
                len(possible_name) > 2
                and possible_name.isalpha()
                and possible_name.lower() not in self.INVALID_FIRST_WORDS
                and self._is_valid_name_candidate(possible_name)
                and not normalize_phone(possible_name)
            ):
                return possible_name.title()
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

    def extract_requirements(self, raw_message: str, intent: str, looks_like_requirement) -> str | None:
        if len(str(raw_message or "").strip()) > 5 and (intent in {"product_inquiry", "lead_capture", "pricing"} or looks_like_requirement(raw_message)):
            return str(raw_message)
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
