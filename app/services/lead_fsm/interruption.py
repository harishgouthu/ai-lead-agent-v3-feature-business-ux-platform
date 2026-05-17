from __future__ import annotations


class LeadInterruptionEngine:
    def is_interrupting_question(self, intent: str, message: str) -> bool:
        msg = str(message or "").strip().lower()
        if not msg:
            return False
        if intent in {"general", "services", "pricing", "contact", "documents"} and len(msg.split()) >= 3:
            return True
        return any(msg.startswith(p) for p in ("what", "who", "where", "when", "why", "how", "tell me", "explain"))

    def should_pause_fsm(self, current_state: str, intent: str, message: str) -> bool:
        return current_state in {"collecting", "confirming"} and self.is_interrupting_question(intent, message)

    def should_resume_fsm(self, paused_state: str | None, message: str) -> bool:
        return bool(paused_state) and bool(str(message or "").strip())
