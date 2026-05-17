from __future__ import annotations

from typing import Any


class LeadCollectionCoordinator:
    def determine_missing_fields(self, lead_data: dict[str, Any], required_fields: list[str]) -> list[str]:
        return [field for field in required_fields if not str(lead_data.get(field, "")).strip()]

    def determine_next_field(self, lead_data: dict[str, Any], required_fields: list[str]) -> str | None:
        missing = self.determine_missing_fields(lead_data, required_fields)
        return missing[0] if missing else None

    def merge_extracted_entities(self, lead_data: dict[str, Any], extracted: Any) -> dict[str, Any]:
        merged = dict(lead_data)
        if getattr(extracted, "phone", None):
            merged["phone"] = extracted.phone
        if "name" not in merged and getattr(extracted, "name", None):
            merged["name"] = extracted.name
        if getattr(extracted, "requirements", None):
            merged["requirement"] = extracted.requirements
        return merged

    def should_auto_complete(self, lead_data: dict[str, Any], required_fields: list[str]) -> bool:
        return not self.determine_missing_fields(lead_data, required_fields)

    def normalize_partial_lead(self, lead_data: dict[str, Any]) -> dict[str, Any]:
        return {k: v for k, v in lead_data.items() if str(v or "").strip()}

    def resolve_collection_step(self, lead_data: dict[str, Any], required_fields: list[str]) -> dict[str, Any]:
        missing = self.determine_missing_fields(lead_data, required_fields)
        return {
            "missing_fields": missing,
            "next_field": missing[0] if missing else "confirm",
            "is_complete": len(missing) == 0,
        }
