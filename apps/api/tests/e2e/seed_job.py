"""Insert one fictional job into the disposable Playwright database."""

import asyncio
import sys
from datetime import UTC, datetime

sys.path.insert(0, "/app")

from sqlalchemy import select
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app.core.config import get_settings
from app.models import Company, JobPosting, JobSource
from app.services.normalize import company_key, content_hash, normalize_company, normalize_location

TITLE = "E2E Data Engineer"
COMPANY_NAME = "Example Test Labs"
LOCATION = "Test City"
DESCRIPTION = (
    "Required skills: Python, SQL, and Kubernetes. Apache Spark is a preferred skill. "
    "This fictional role exists only in the disposable browser-test database."
)
EXTERNAL_ID = "skill-gap-radar-cowork-e2e-data-engineer"


async def seed() -> None:
    settings = get_settings()
    engine = create_async_engine(settings.DATABASE_URL)
    factory = async_sessionmaker(engine, expire_on_commit=False)
    try:
        async with factory() as session:
            source = await session.scalar(
                select(JobSource).where(JobSource.key == "cowork-e2e-synthetic")
            )
            if source is None:
                source = JobSource(
                    key="cowork-e2e-synthetic",
                    name="Cowork E2E synthetic fixture",
                    kind="file",
                    is_synthetic=True,
                    licence="Fictional test data in isolated disposable database",
                )
                session.add(source)
                await session.flush()
            company_normalized = normalize_company(COMPANY_NAME)
            company_key_value = company_key(company_normalized)
            company = await session.scalar(
                select(Company).where(Company.normalized_name == company_key_value)
            )
            if company is None:
                company = Company(name=company_normalized, normalized_name=company_key_value)
                session.add(company)
                await session.flush()
            description_hash = content_hash(TITLE, company_normalized, LOCATION, DESCRIPTION)
            posting = await session.scalar(
                select(JobPosting).where(
                    JobPosting.source_id == source.id,
                    JobPosting.external_id == EXTERNAL_ID,
                )
            )
            if posting is None:
                posting = JobPosting(
                    source_id=source.id,
                    external_id=EXTERNAL_ID,
                    content_hash=description_hash,
                    title=TITLE,
                    company_id=company.id,
                    location_raw=LOCATION,
                    location=normalize_location(LOCATION),
                    country="zz",
                    description=DESCRIPTION,
                    posted_at=datetime.now(UTC),
                    extraction_status="pending",
                )
                session.add(posting)
            else:
                posting.content_hash = description_hash
                posting.description = DESCRIPTION
                posting.title = TITLE
                posting.company_id = company.id
            await session.commit()
    finally:
        await engine.dispose()


if __name__ == "__main__":
    asyncio.run(seed())
    print("Inserted the fictional Cowork E2E job fixture.")
