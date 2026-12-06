"""Celery app for background work: ingestion, extraction, embeddings, parsing, forecasts.

Run with:  celery -A app.workers.celery_app worker --loglevel=INFO
"""

import logging
from typing import Any

from celery import Celery
from celery.schedules import crontab
from celery.signals import after_setup_logger

from app.core.config import get_settings

settings = get_settings()

celery_app = Celery(
    "skillradar",
    broker=settings.REDIS_URL,
    backend=settings.REDIS_URL,
    include=["app.workers.tasks"],
)

celery_app.conf.update(
    task_serializer="json",
    result_serializer="json",
    accept_content=["json"],  # never unpickle messages from the broker
    timezone="UTC",
    enable_utc=True,
    task_acks_late=True,  # a task killed mid-run is redelivered, so tasks must be idempotent
    task_reject_on_worker_lost=True,
    worker_prefetch_multiplier=1,
    # Ingestion of many pages (with polite delays) and extraction can take a while.
    task_soft_time_limit=1800,
    task_time_limit=1900,
    result_expires=60 * 60 * 24,
    broker_connection_retry_on_startup=True,
)

# Recurring work. Only the forecast refresh is scheduled: it reads stored data and calls no
# external service. Recurring Adzuna ingestion is deliberately NOT scheduled (owner decision
# 2026-12-06); tests/unit/test_forecast_schedule.py fails if an ingestion task is added here.
SCHEDULED_TASKS: dict[str, dict[str, object]] = {}
if settings.FORECAST_SCHEDULE_ENABLED:
    SCHEDULED_TASKS["forecast-weekly"] = {
        "task": "forecast.run",
        "schedule": crontab(hour=3, minute=0, day_of_week="mon"),
        "args": ("scheduled",),
    }
celery_app.conf.beat_schedule = SCHEDULED_TASKS


@after_setup_logger.connect
def _quiet_http_loggers(*_: Any, **__: Any) -> None:
    # httpx logs request URLs at INFO; Adzuna's API key is a query parameter.
    for name in ("httpx", "httpcore"):
        logging.getLogger(name).setLevel(logging.WARNING)
