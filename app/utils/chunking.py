from collections.abc import Iterable


def chunk_text(text: str, chunk_size: int = 512, overlap: int = 100) -> list[str]:
    words = text.split()
    if not words:
        return []
    chunks: list[str] = []
    step = max(1, chunk_size - overlap)
    for i in range(0, len(words), step):
        chunk_words = words[i : i + chunk_size]
        if chunk_words:
            chunks.append(' '.join(chunk_words))
    return chunks


def sliding_window(items: Iterable[str], limit: int) -> list[str]:
    arr = list(items)
    return arr[-limit:]
