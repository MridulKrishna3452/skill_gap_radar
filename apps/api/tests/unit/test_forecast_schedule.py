"""The scheduler runs only the forecast refresh. Recurring Adzuna ingestion stays off until the
owner approves it (2026-12-06), so this test fails if an ingestion task is ever scheduled."""

from app.core.config import Settings
from app.workers.celery_app import SCHEDULED_TASKS, celery_app


def test_only_the_forecast_refresh_is_scheduled() -> None:
    tasks = {entry["task"] for entry in celery_app.conf.beat_schedule.values()}
    assert tasks <= {"forecast.run"}
    assert not any("ingest" in str(t) or "adzuna" in str(t).lower() for t in tasks)
    assert set(SCHEDULED_TASKS) <= {"forecast-weekly"}


def test_the_forecast_task_is_registered() -> None:
    import app.workers.tasks  # noqa: F401  (registers tasks)

    assert "forecast.run" in celery_app.tasks


def test_schedule_can_be_disabled_and_thresholds_have_the_approved_defaults() -> None:
    settings = Settings(ENV="test")
    assert settings.FORECAST_MIN_HISTORY_MONTHS == 18
    assert settings.FORECAST_MIN_POSTINGS == 30
    assert settings.FORECAST_MAX_SMAPE == 30.0
    assert settings.FORECAST_GROWTH_WEIGHT == 0.5
    assert Settings(ENV="test", FORECAST_SCHEDULE_ENABLED=False).FORECAST_SCHEDULE_ENABLED is False
