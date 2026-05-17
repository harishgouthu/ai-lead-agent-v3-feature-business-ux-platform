class ConversationInterruptionCoordinator:
    def route(self, interruption_type: str) -> str:
        mapping = {
            "informational": "resume_with_retrieval",
            "retrieval": "refresh_context_then_resume",
            "multilingual": "preserve_language_then_resume",
            "topic_switch": "checkpoint_then_switch",
        }
        return mapping.get(interruption_type, "resume_safe")
