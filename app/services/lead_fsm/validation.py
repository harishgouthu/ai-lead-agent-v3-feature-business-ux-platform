from __future__ import annotations

import re

from app.services.lead_fsm.models import ValidationResult


class LeadValidationEngine:
    def is_valid_name(self, value: str) -> ValidationResult:
        raw = str(value or "").strip()
        invalid_patterns = [r"^what is\s+", r"^who is\s+", r"^tell me about\s+", r"^about\s+", r"^pricing", r"^services", r"^contact", r"^explain"]
        if len(raw) < 2 or any(re.search(pattern, raw.lower()) for pattern in invalid_patterns) or any(char.isdigit() for char in raw):
            return ValidationResult(is_valid=False, error_code="invalid_name")
        return ValidationResult(is_valid=True, normalized_value=raw.title())

    def is_valid_phone(self, value: str, normalize_phone) -> ValidationResult:
        normalized = normalize_phone(value or "")
        if not normalized:
            return ValidationResult(is_valid=False, error_code="invalid_phone")
        return ValidationResult(is_valid=True, normalized_value=normalized)

    def is_valid_email(self, value: str) -> ValidationResult:
        raw = str(value or "").strip()
        if not raw or not re.match(r"^[\w.%-]+@[\w.-]+\.[A-Za-z]{2,}$", raw):
            return ValidationResult(is_valid=False, error_code="invalid_email")
        return ValidationResult(is_valid=True, normalized_value=raw)

    def is_valid_budget(self, value: str) -> ValidationResult:
        raw = str(value or "").strip().lower()
        if not raw:
            return ValidationResult(is_valid=False, error_code="invalid_budget")
        if not re.search(r"\d", raw):
            return ValidationResult(is_valid=False, error_code="invalid_budget")
        return ValidationResult(is_valid=True, normalized_value=value)
