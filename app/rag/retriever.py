from app.rag.embeddings import embed_texts
from app.rag.vector_store import vector_store


async def retrieve_context(client_id: str, query: str, top_k: int = 5, threshold: float = 0.3) -> list[str]:
    vector = embed_texts([query])
    results = await vector_store.search(client_id, vector, top_k=top_k)
    return [chunk for chunk, score in results if score >= threshold]
