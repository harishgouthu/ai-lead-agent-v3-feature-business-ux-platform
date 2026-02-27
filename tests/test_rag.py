from app.utils.chunking import chunk_text


def test_chunking():
    chunks = chunk_text('one two three four five', chunk_size=2, overlap=1)
    assert len(chunks) >= 3
