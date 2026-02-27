"""Chunking helpers for RAG ingestion."""

from __future__ import annotations

from collections.abc import Iterable


class RecursiveCharacterTextSplitter:
    """A lightweight recursive splitter with overlap."""

    def __init__(self, chunk_size: int = 512, chunk_overlap: int = 100) -> None:
        self.chunk_size = chunk_size
        self.chunk_overlap = chunk_overlap

    def split_text(self, text: str) -> list[str]:
        """Split text by token-like words with overlap."""
        words = text.split()
        if not words:
            return []
        step = max(1, self.chunk_size - self.chunk_overlap)
        chunks: list[str] = []
        for start in range(0, len(words), step):
            part = words[start : start + self.chunk_size]
            if part:
                chunks.append(" ".join(part))
        return chunks


def chunk_text(text: str, chunk_size: int = 512, overlap: int = 100) -> list[str]:
    """Split text into overlapping chunks."""
    splitter = RecursiveCharacterTextSplitter(chunk_size=chunk_size, chunk_overlap=overlap)
    return splitter.split_text(text)


def sliding_window(items: Iterable[str], limit: int) -> list[str]:
    """Return only the last N items."""
    arr = list(items)
    return arr[-limit:]
