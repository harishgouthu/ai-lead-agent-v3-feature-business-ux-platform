from __future__ import annotations

from app.services.lead_fsm.models import RetryDecision


class LeadRetryEngine:
    def increment_retry(self, retry_count: int) -> int:
        return int(retry_count) + 1

    def retry_limit_reached(self, retry_count: int, limit: int = 3) -> bool:
        return retry_count > limit

    def should_abort(self, retry_count: int, limit: int = 3) -> bool:
        return self.retry_limit_reached(retry_count, limit)

    def build_retry_prompt(self, field: str) -> str:
        prompts = {
            "name": "Please share your name to continue.",
            "phone": "Please share a valid phone number with country code.",
            "confirm": "Please reply with yes or no to confirm.",
        }
        return prompts.get(field, "Could you please clarify?")

    def decision(self, retry_count: int, limit: int = 3) -> RetryDecision:
        return RetryDecision(retry_count=retry_count, should_abort=retry_count > limit, retry_limit_reached=retry_count > limit)
