class TokenBudgetManager:
    def allocate(self, total_budget: int = 6000) -> dict[str, int]:
        history = int(total_budget * 0.35)
        retrieval = int(total_budget * 0.4)
        memory = int(total_budget * 0.15)
        instructions = total_budget - history - retrieval - memory
        return {"history": history, "retrieval": retrieval, "memory": memory, "instructions": instructions}
