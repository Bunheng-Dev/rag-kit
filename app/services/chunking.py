from collections.abc import Sequence


def chunk_text(text: str, size: int = 900, overlap: int = 180) -> list[str]:
    """Split text into bounded overlapping chunks, preferring whitespace boundaries."""
    if size <= 0 or overlap < 0 or overlap >= size:
        raise ValueError("size must be positive and overlap must be between zero and size")
    text = " ".join(text.split())
    chunks: list[str] = []
    start = 0
    while start < len(text):
        end = min(start + size, len(text))
        if end < len(text):
            boundary = text.rfind(" ", start + size // 2, end)
            if boundary > start:
                end = boundary
        chunk = text[start:end].strip()
        if chunk:
            chunks.append(chunk)
        if end >= len(text):
            break
        start = max(start + 1, end - overlap)
    return chunks


def chunk_pages(pages: Sequence[str], size: int = 900, overlap: int = 180) -> list[tuple[int, int, str]]:
    """Return (1-based page number, per-page chunk index, text) tuples."""
    result = []
    for page_number, page in enumerate(pages, start=1):
        result.extend((page_number, index, chunk) for index, chunk in enumerate(chunk_text(page, size, overlap)))
    return result
