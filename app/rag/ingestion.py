from pathlib import Path

import pdfplumber
from bs4 import BeautifulSoup

from app.rag.embeddings import embed_texts
from app.rag.vector_store import vector_store
from app.utils.chunking import chunk_text
from app.utils.text import sanitize_text

ALLOWED_TYPES = {'.pdf', '.txt', '.html'}


def parse_document(path: Path) -> str:
    suffix = path.suffix.lower()
    if suffix not in ALLOWED_TYPES:
        raise ValueError('Unsupported file type')
    if suffix == '.pdf':
        with pdfplumber.open(path) as pdf:
            return '\n'.join((page.extract_text() or '') for page in pdf.pages)
    if suffix == '.html':
        html = path.read_text(encoding='utf-8')
        return BeautifulSoup(html, 'html.parser').get_text(' ')
    return path.read_text(encoding='utf-8')


async def ingest_document(client_id: str, file_path: Path) -> int:
    raw_text = parse_document(file_path)
    cleaned = sanitize_text(raw_text, max_len=200000)
    chunks = chunk_text(cleaned, chunk_size=512, overlap=100)
    if not chunks:
        return 0
    vectors = embed_texts(chunks)
    await vector_store.add(client_id, vectors, chunks)
    return len(chunks)
