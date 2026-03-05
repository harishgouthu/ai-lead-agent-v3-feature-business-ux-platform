from __future__ import annotations

"""
agents/tools.py — Agent Tool Functions

Thin, stateless utility functions available to the orchestrator and
future LLM tool-calling pipelines.

Design rules:
  - Every function is pure or has explicit, documented side effects
  - No function mutates its inputs
  - All functions are independently testable
  - search_knowledge is the only async function (I/O bound)

Current tools:
  search_knowledge(query, client_id, top_k) — vector search over tenant knowledge base
  get_business_info(client_config)           — extract business description from client config
  capture_lead_field(context_data, field, value) — safe immutable lead field update
"""

import logging

from app.rag.retriever import retrieve_context

logger = logging.getLogger(__name__)

# ── Knowledge retrieval ────────────────────────────────────────────────────────

async def search_knowledge(
    query: str,
    client_id: str,
    top_k: int = 5,
    threshold: float = 0.3,
) -> list[str]:
    """
    Search the tenant's knowledge base for chunks relevant to `query`.

    Thin wrapper over retrieve_context() — provides a stable tool interface
    so orchestrator and future agent pipelines don't import RAG internals directly.

    Args:
        query:     User query or extracted keyword string
        client_id: Tenant scope
        top_k:     Max number of chunks to return
        threshold: Minimum cosine similarity score (0.0–1.0)

    Returns:
        List of relevant text chunks, ordered by relevance.
        Empty list if no results above threshold.
    """
    if not query or not query.strip():
        logger.debug("search_knowledge: empty query — skipping retrieval")
        return []

    results = await retrieve_context(
        client_id=client_id,
        query=query,
        top_k=top_k,
        threshold=threshold,
    )

    logger.debug(
        "search_knowledge: client_id=%s query_len=%d results=%d",
        client_id, len(query), len(results),
    )
    return results


# ── Client config accessors ────────────────────────────────────────────────────

def get_business_info(client_config: dict) -> str:
    """
    Extract the business description string from client config.

    Used to inject static business context into prompts when RAG
    retrieval returns no results.

    Args:
        client_config: Client.config dict (may be None or empty)

    Returns:
        Business info string, or empty string if not configured.
    """
    if not client_config or not isinstance(client_config, dict):
        return ""
    return str(client_config.get("business_info", "")).strip()


# ── Lead data helpers ──────────────────────────────────────────────────────────

def capture_lead_field(
    context_data: dict[str, str],
    field: str,
    value: str,
) -> dict[str, str]:
    """
    Return a new context_data dict with `field` set to `value`.

    Intentionally immutable — does NOT modify the input dict.
    Callers should reassign: context_data = capture_lead_field(...)

    Args:
        context_data: Current lead context (name/phone/requirement collected so far)
        field:        Field name to set (e.g. "name", "phone", "requirement")
        value:        Value provided by the user

    Returns:
        New dict with the field added/updated.
    """
    if not field or not field.strip():
        logger.warning("capture_lead_field: empty field name — ignoring")
        return dict(context_data)

    updated = {**context_data, field.strip(): value.strip()}
    logger.debug("capture_lead_field: field=%s updated context keys=%s", field, list(updated.keys()))
    return updated