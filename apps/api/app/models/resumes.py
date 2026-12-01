"""Resumes (with their analysis) and posting embeddings.

A resume's file and extracted text are personal data: only its owner can read them through
the API, and deleting the user deletes their resumes (ON DELETE CASCADE).
"""

import uuid
from datetime import datetime
from typing import Any

from pgvector.sqlalchemy import Vector
from sqlalchemy import (
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    LargeBinary,
    SmallInteger,
    String,
    Text,
    UniqueConstraint,
    func,
)
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, deferred, mapped_column

from app.db.base import Base

EMBEDDING_DIM = 384


class Resume(Base):
    __tablename__ = "resumes"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    user_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), index=True
    )
    filename: Mapped[str] = mapped_column(String(255))
    kind: Mapped[str] = mapped_column(String(8))  # pdf | docx
    # Private storage keyed by content hash: the same file uploaded twice is one row.
    sha256: Mapped[str] = mapped_column(String(64))
    size_bytes: Mapped[int] = mapped_column(Integer)
    content: Mapped[bytes] = deferred(mapped_column(LargeBinary))
    status: Mapped[str] = mapped_column(String(20), server_default="queued")
    error: Mapped[str | None] = mapped_column(Text)
    uploaded_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    parsed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    # Analysis (null until parsed). Offsets in `sections` and `skills` point into `text`.
    analyzer_version: Mapped[str | None] = mapped_column(String(20))
    page_count: Mapped[int | None] = mapped_column(SmallInteger)
    text: Mapped[str | None] = deferred(mapped_column(Text))
    sections: Mapped[list[dict[str, Any]] | None] = mapped_column(JSONB)
    contact_flags: Mapped[dict[str, bool] | None] = mapped_column(JSONB)
    skills: Mapped[list[dict[str, Any]] | None] = mapped_column(JSONB)
    ats_checks: Mapped[list[dict[str, Any]] | None] = mapped_column(JSONB)
    ats_score: Mapped[int | None] = mapped_column(SmallInteger)
    feedback: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    embedding: Mapped[list[float] | None] = deferred(mapped_column(Vector(EMBEDDING_DIM)))
    embedding_model: Mapped[str | None] = mapped_column(String(120))
    # How the text was obtained: {method: text|ocr|mixed, ocr_pages, ocr_confidence,
    # ocr_lines, ocr_low_confidence_lines, line_low_confidence_threshold}.
    extraction: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    # Per OCR line: {start, end, page, bbox: [x0, y0, x1, y1] in PDF points, confidence};
    # offsets point into `text`, so highlights can be drawn on the original page image.
    ocr_spans: Mapped[list[dict[str, Any]] | None] = deferred(mapped_column(JSONB))

    __table_args__ = (
        UniqueConstraint("user_id", "sha256"),
        CheckConstraint("kind IN ('pdf', 'docx')", name="kind"),
        CheckConstraint("status IN ('queued', 'parsing', 'parsed', 'failed')", name="status"),
        CheckConstraint("ats_score IS NULL OR ats_score BETWEEN 0 AND 100", name="ats_score"),
    )


class PostingEmbedding(Base):
    """One embedding per posting, recomputed when the embedded text or the model changes."""

    __tablename__ = "posting_embeddings"

    posting_id: Mapped[int] = mapped_column(
        ForeignKey("job_postings.id", ondelete="CASCADE"), primary_key=True
    )
    embedding: Mapped[list[float]] = mapped_column(Vector(EMBEDDING_DIM))
    model: Mapped[str] = mapped_column(String(120))
    text_hash: Mapped[str] = mapped_column(String(64))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())

    __table_args__ = (
        # Approximate nearest-neighbour search by cosine distance.
        Index(
            "ix_posting_embeddings_embedding_hnsw",
            "embedding",
            postgresql_using="hnsw",
            postgresql_with={"m": 16, "ef_construction": 64},
            postgresql_ops={"embedding": "vector_cosine_ops"},
        ),
    )
