"""Compare original upload bytes and parsed source hash without printing resume data."""

import asyncio
import hashlib
import sys
import uuid

sys.path.insert(0, "/app")

from sqlalchemy import select
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from sqlalchemy.orm import undefer

from app.core.config import get_settings
from app.models import Resume


async def verify(resume_id: uuid.UUID, content_hash: str, text_hash: str) -> None:
    engine = create_async_engine(get_settings().DATABASE_URL)
    try:
        async with async_sessionmaker(engine)() as session:
            resume = await session.scalar(
                select(Resume)
                .where(Resume.id == resume_id)
                .options(undefer(Resume.content), undefer(Resume.text))
            )
            if resume is None or resume.content is None or resume.text is None:
                raise SystemExit("Original resume source is missing")
            if (
                resume.sha256 != content_hash
                or hashlib.sha256(resume.content).hexdigest() != content_hash
                or hashlib.sha256(resume.text.encode("utf-8")).hexdigest() != text_hash
            ):
                raise SystemExit("Original resume source hash changed")
    finally:
        await engine.dispose()


if __name__ == "__main__":
    asyncio.run(verify(uuid.UUID(sys.argv[1]), sys.argv[2], sys.argv[3]))
    print("Original resume byte and parsed-text hashes are unchanged.")
