from app.rag.retriever import retrieve_context


async def search_knowledge(query: str, client_id: str, top_k: int = 5) -> list[str]:
    return await retrieve_context(client_id, query, top_k=top_k)


def get_business_info(client_config: dict[str, str]) -> str:
    return client_config.get('business_info', '')


def capture_lead_field(context_data: dict[str, str], field: str, value: str) -> dict[str, str]:
    context_data[field] = value
    return context_data
