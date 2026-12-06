"""Split text into chunks small enough for the embedding model (it reads about 256 word
pieces, so chunks target 180 words) without cutting through a sentence where avoidable."""

import re

MAX_WORDS = 180
OVERLAP_WORDS = 30
MIN_WORDS = 5

_SENTENCE = re.compile(r"(?<=[.!?])\s+|\n{2,}")


def chunk_text(text: str, *, max_words: int = MAX_WORDS, overlap: int = OVERLAP_WORDS) -> list[str]:
    """Deterministic chunks of at most `max_words` words, in order. Text shorter than the
    limit is one chunk. Consecutive chunks of a long text share `overlap` words so a fact
    that straddles a boundary is still found. Empty or whitespace-only text gives no chunks."""
    if max_words <= overlap:
        raise ValueError("max_words must exceed overlap")
    cleaned = re.sub(r"[ \t]+", " ", text).strip()
    if not cleaned:
        return []
    if len(cleaned.split()) <= max_words:
        return [cleaned]

    sentences = [s.strip() for s in _SENTENCE.split(cleaned) if s and s.strip()]
    # Every unit is at most `step` words, so a carried overlap plus a unit never exceeds
    # max_words.
    step = max_words - overlap
    units: list[list[str]] = []
    for sentence in sentences:
        words = sentence.split()
        units.extend(words[i : i + step] for i in range(0, len(words), step))

    chunks: list[list[str]] = []
    current: list[str] = []
    for unit in units:
        if current and len(current) + len(unit) > max_words:
            chunks.append(current)
            current = current[-overlap:] if overlap else []
        current = [*current, *unit]
    if current and (not chunks or len(current) > overlap):
        chunks.append(current)
    return [" ".join(c) for c in chunks if len(c) >= MIN_WORDS or len(chunks) == 1]
