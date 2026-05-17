from .types import PromptContext


class FSMPromptModule:
    def build(self, context: PromptContext) -> str:
        if context.fsm_state == "collecting":
            return "LEAD COLLECTION MODE: Ask only for one missing field, concise response."
        if context.fsm_state == "confirming":
            return "CONFIRMATION MODE: Show captured details and ask YES/NO only."
        if context.intent == "lead_capture":
            return "LEAD QUALIFICATION MODE: Ask minimal helpful questions without pressure."
        return "FSM MODE: Standard conversational response mode."
