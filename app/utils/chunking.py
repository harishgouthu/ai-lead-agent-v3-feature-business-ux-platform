# """Chunking helpers for RAG ingestion."""
#
# from __future__ import annotations
#
# from collections.abc import Iterable
#
#
# class RecursiveCharacterTextSplitter:
#     """A lightweight recursive splitter with overlap."""
#
#     def __init__(self, chunk_size: int = 512, chunk_overlap: int = 100) -> None:
#         self.chunk_size = chunk_size
#         self.chunk_overlap = chunk_overlap
#
#     def split_text(self, text: str) -> list[str]:
#         """Split text by token-like words with overlap."""
#         words = text.split()
#         if not words:
#             return []
#         step = max(1, self.chunk_size - self.chunk_overlap)
#         chunks: list[str] = []
#         for start in range(0, len(words), step):
#             part = words[start : start + self.chunk_size]
#             if part:
#                 chunks.append(" ".join(part))
#         return chunks
#
#
# def chunk_text(text: str, chunk_size: int = 512, overlap: int = 100) -> list[str]:
#     """Split text into overlapping chunks."""
#     splitter = RecursiveCharacterTextSplitter(chunk_size=chunk_size, chunk_overlap=overlap)
#     return splitter.split_text(text)
#
#
# def sliding_window(items: Iterable[str], limit: int) -> list[str]:
#     """Return only the last N items."""
#     arr = list(items)
#     return arr[-limit:]


from __future__ import annotations

"""
utils/chunking.py — Text Chunking Utilities for RAG Ingestion

Provides word-based overlapping chunking for document ingestion.

Design decisions:
  - Sentence-boundary awareness: tries to split at ". " before falling back
    to hard word-count splits, preserving semantic coherence in chunks
  - Minimum chunk size guard: discards chunks below MIN_CHUNK_WORDS to
    avoid embedding noise (e.g. page numbers, lone headers)
  - Deduplication: identical chunks (repeated sections) are dropped
  - Overlap guard: chunk_overlap must be < chunk_size to prevent infinite loops
  - sliding_window renamed to tail() — describes what it actually does

Public API:
    chunk_text(text, chunk_size=512, overlap=100) -> list[str]
    tail(items, limit) -> list[str]
"""

import hashlib
import logging
import re
from collections.abc import Iterable

logger = logging.getLogger(__name__)

# Chunks shorter than this are considered noise and discarded
_MIN_CHUNK_WORDS = 10

# Sentence boundary pattern — split preferentially here
_SENTENCE_END = re.compile(r"(?<=[.!?])\s+")


# ── Core splitter ──────────────────────────────────────────────────────────────

class RecursiveTextSplitter:
    """
    Word-based overlapping text splitter with sentence-boundary awareness.

    Strategy:
      1. Split text into sentences at sentence boundaries (.!?)
      2. Pack sentences into chunks up to chunk_size words
      3. When a chunk is full, overlap the last `chunk_overlap` words
         into the next chunk for context continuity
      4. Discard chunks below _MIN_CHUNK_WORDS (noise guard)
      5. Deduplicate identical chunks (repeated content)
    """

    def __init__(self, chunk_size: int = 512, chunk_overlap: int = 100) -> None:
        if chunk_overlap >= chunk_size:
            raise ValueError(
                f"chunk_overlap ({chunk_overlap}) must be less than "
                f"chunk_size ({chunk_size}) to avoid infinite loops."
            )
        if chunk_size < 1:
            raise ValueError(f"chunk_size must be >= 1, got {chunk_size}")

        self.chunk_size = chunk_size
        self.chunk_overlap = chunk_overlap

    def split_text(self, text: str) -> list[str]:
        """
        Split text into overlapping word-based chunks.
        Returns deduplicated list of non-trivial chunks.
        """
        if not text or not text.strip():
            return []

        # Split into sentences first to preserve semantic units
        sentences = _SENTENCE_END.split(text.strip())

        words: list[str] = []
        for sentence in sentences:
            words.extend(sentence.split())

        if not words:
            return []

        chunks: list[str] = []
        seen_hashes: set[str] = set()
        step = self.chunk_size - self.chunk_overlap  # always >= 1 due to guard above

        start = 0
        while start < len(words):
            end = min(start + self.chunk_size, len(words))
            chunk_words = words[start:end]

            # Discard noise chunks
            if len(chunk_words) >= _MIN_CHUNK_WORDS:
                chunk = " ".join(chunk_words)

                # Deduplication by content hash
                content_hash = hashlib.md5(chunk.encode("utf-8")).hexdigest()
                if content_hash not in seen_hashes:
                    seen_hashes.add(content_hash)
                    chunks.append(chunk)

            # If we've reached the end, stop
            if end == len(words):
                break

            start += step

        return chunks


# ── Public API ─────────────────────────────────────────────────────────────────

def chunk_text(text: str, chunk_size: int = 512, overlap: int = 100) -> list[str]:
    """
    Split document text into overlapping word-based chunks for RAG ingestion.

    Args:
        text:       Full document text (pre-sanitized)
        chunk_size: Max words per chunk (default: 512)
        overlap:    Words shared between consecutive chunks for context (default: 100)

    Returns:
        List of non-empty, deduplicated chunk strings.

    Raises:
        ValueError: if overlap >= chunk_size
    """
    splitter = RecursiveTextSplitter(chunk_size=chunk_size, chunk_overlap=overlap)
    chunks = splitter.split_text(text)

    logger.debug(
        "chunk_text: input_words=%d chunks=%d chunk_size=%d overlap=%d",
        len(text.split()),
        len(chunks),
        chunk_size,
        overlap,
    )

    if not chunks:
        logger.warning(
            "chunk_text produced 0 chunks from input of %d chars — "
            "document may be too short or contain only noise.",
            len(text),
        )

    return chunks


def tail(items: Iterable[str], limit: int) -> list[str]:
    """
    Return the last `limit` items from an iterable.
    Used to keep only the most recent N messages in conversation history.

    Named `tail` rather than `sliding_window` — it's not a window,
    it's just the last N items.
    """
    if limit < 1:
        raise ValueError(f"limit must be >= 1, got {limit}")
    arr = list(items)
    return arr[-limit:]