"""Application settings, read from environment variables (and a local .env in development)."""

import secrets
from functools import lru_cache
from typing import Annotated, Literal

from pydantic import Field, PrivateAttr, SecretStr, field_validator, model_validator
from pydantic_settings import BaseSettings, NoDecode, SettingsConfigDict

Environment = Literal["development", "test", "production"]
CoworkMockScenario = Literal["valid", "multiple", "malformed", "unsupported", "provider_error"]

MIN_JWT_SECRET_LENGTH = 32
RATE_LIMIT_SETTINGS = (
    "RATE_LIMIT_LOGIN",
    "RATE_LIMIT_LOGIN_IP",
    "RATE_LIMIT_REGISTER",
    "RATE_LIMIT_REFRESH",
    "RATE_LIMIT_EXPENSIVE",
    "RATE_LIMIT_PUBLIC",
)


def parse_rate(value: str) -> tuple[int, int]:
    """'5/60' -> (5 requests, 60 seconds)."""
    try:
        count, seconds = (int(part) for part in value.split("/"))
    except ValueError as exc:
        raise ValueError(f"Rate limit '{value}' must look like '<count>/<seconds>'") from exc
    if count < 1 or seconds < 1:
        raise ValueError(f"Rate limit '{value}' must be positive")
    return count, seconds


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        # Repo-root .env (shared with docker compose), then an optional apps/api/.env override.
        # Neither file exists inside the container, where config comes from the environment.
        env_file=("../../.env", ".env"),
        env_file_encoding="utf-8",
        extra="ignore",
    )

    APP_NAME: str = "SkillRadar AI"
    APP_VERSION: str = "2.0.0.dev0"
    ENV: Environment = "development"
    LOG_LEVEL: Literal["DEBUG", "INFO", "WARNING", "ERROR"] = "INFO"
    API_PREFIX: str = "/api/v1"

    # Defaults match the docker compose host ports (see .env.example).
    DATABASE_URL: str = "postgresql+asyncpg://skillradar:skillradar@127.0.0.1:5433/skillradar"
    DB_POOL_SIZE: int = Field(default=5, ge=1, le=50)
    DB_MAX_OVERFLOW: int = Field(default=10, ge=0, le=100)

    REDIS_URL: str = "redis://127.0.0.1:6380/0"

    # NoDecode: accept a plain comma-separated string instead of JSON.
    CORS_ORIGINS: Annotated[list[str], NoDecode] = ["http://localhost:3000"]

    JWT_SECRET: SecretStr = SecretStr("")

    # Authentication (Phase 2; design in docs/security.md).
    JWT_ISSUER: str = "skillradar-api"
    JWT_AUDIENCE: str = "skillradar"
    ACCESS_TOKEN_MINUTES: int = Field(default=15, ge=1, le=60)
    REFRESH_TOKEN_DAYS: int = Field(default=14, ge=1, le=60)
    # A refresh-token family (one login) can be rotated for at most this long.
    REFRESH_FAMILY_MAX_DAYS: int = Field(default=30, ge=1, le=180)
    # The refresh cookie is Secure unless this is turned off (only allowed outside production,
    # for plain-http local development).
    COOKIE_SECURE: bool = True
    ALLOW_REGISTRATION: bool = True

    # Google sign-in through Firebase Authentication. Empty project id = feature off (404-style
    # 503 from the endpoint). Verifying ID tokens needs only the project id: Google's public
    # signing keys are fetched on demand. A service-account file is optional (never in git).
    FIREBASE_PROJECT_ID: str = ""
    FIREBASE_CREDENTIALS_FILE: str = ""
    # A Firebase ID token older than this (since the user actually signed in) is refused.
    FIREBASE_AUTH_MAX_AGE_SECONDS: int = Field(default=300, ge=30, le=3600)
    LOGIN_MAX_FAILURES: int = Field(default=5, ge=1, le=50)
    LOCKOUT_MINUTES: int = Field(default=15, ge=1, le=1440)
    # Rate limits: "<count>/<seconds>".
    RATE_LIMIT_LOGIN: str = "5/60"
    RATE_LIMIT_LOGIN_IP: str = "20/3600"
    RATE_LIMIT_REGISTER: str = "5/3600"
    RATE_LIMIT_REFRESH: str = "30/60"
    RATE_LIMIT_EXPENSIVE: str = "30/60"
    RATE_LIMIT_PUBLIC: str = "120/60"
    # Proxies whose X-Forwarded-For header is trusted for the client IP (exact IPs).
    TRUSTED_PROXIES: Annotated[list[str], NoDecode] = []

    # Resumes (Phase 3; design in docs/decisions.md). Parsing runs only in the worker.
    RESUME_MAX_BYTES: int = Field(default=5 * 1024 * 1024, ge=1024)
    RESUME_MAX_PAGES: int = Field(default=6, ge=1, le=50)
    # DOCX files are ZIP archives: bound what the worker will decompress (zip-bomb defence).
    RESUME_MAX_UNZIPPED_BYTES: int = Field(default=20 * 1024 * 1024, ge=1024)
    RESUME_PARSE_SECONDS: int = Field(default=90, ge=5, le=600)
    # OCR for image-based PDF pages (RapidOCR, local ONNX models). Quality gate: a resume read
    # by OCR is refused when its character-weighted confidence is below OCR_MIN_CONFIDENCE,
    # it yields fewer than OCR_MIN_CHARS characters, or more than OCR_MAX_LOW_CONFIDENCE_SHARE
    # of its lines score below 0.70 (the per-line threshold, fixed in services/resume/ocr.py).
    OCR_ENABLED: bool = True
    OCR_DPI: int = Field(default=300, ge=72, le=600)
    # Pages are rendered with the longer side at most this many pixels (RapidOCR shrinks
    # larger images anyway): bounds memory and time per page.
    OCR_MAX_SIDE_PX: int = Field(default=2000, ge=500, le=6000)
    # RapidOCR creates separate ONNX sessions; bound each so concurrent worker tasks do not
    # multiply host-wide thread pools and starve parsing/health requests.
    OCR_INTRA_OP_THREADS: int = Field(default=2, ge=1, le=8)
    # Text lines in the scan itself must be at least this tall (median, in the source image's
    # pixels): below it recognition breaks down even when the engine is confident.
    OCR_MIN_TEXT_HEIGHT_PX: float = Field(default=12.0, ge=1)
    OCR_MIN_CONFIDENCE: float = Field(default=0.80, ge=0, le=1)
    OCR_MIN_CHARS: int = Field(default=200, ge=1)
    OCR_MAX_LOW_CONFIDENCE_SHARE: float = Field(default=0.30, ge=0, le=1)

    # Embeddings: a local ONNX model through fastembed (no external calls once downloaded).
    # "hashing" is a deterministic stand-in for tests (no semantics); refused in production.
    EMBEDDING_BACKEND: Literal["fastembed", "hashing"] = "fastembed"
    EMBEDDING_MODEL: str = "sentence-transformers/all-MiniLM-L6-v2"
    EMBEDDING_DIM: int = 384
    # Where the model files are cached; the Docker image ships them pre-downloaded.
    EMBEDDING_CACHE_DIR: str = ".models"

    # Matching: candidates retrieved by vector similarity, then re-ranked.
    MATCH_CANDIDATES: int = Field(default=200, ge=10, le=2000)
    MATCH_RECENT_MONTHS: int = Field(default=6, ge=1, le=60)

    # LLM feedback on resumes. Empty key = feedback disabled; analysis still works.
    ANTHROPIC_API_KEY: SecretStr = SecretStr("")
    ANTHROPIC_MODEL: str = "claude-sonnet-5"
    FEEDBACK_TIMEOUT_SECONDS: float = Field(default=60.0, gt=0, le=600)
    # Deterministic provider used only by isolated tests and browser E2E. Never enable outside
    # ENV=test; Settings rejects it in development and production.
    COWORK_AI_MOCK_SCENARIO: CoworkMockScenario | None = None

    @property
    def feedback_enabled(self) -> bool:
        return bool(self.ANTHROPIC_API_KEY.get_secret_value()) or (
            self.ENV == "test" and self.COWORK_AI_MOCK_SCENARIO is not None
        )

    # Timeout for dependency checks in /health/ready, in seconds.
    HEALTHCHECK_TIMEOUT: float = Field(default=2.0, gt=0, le=10)

    # Adzuna job search API (https://developer.adzuna.com). Empty = connector disabled.
    ADZUNA_APP_ID: str = ""
    ADZUNA_APP_KEY: SecretStr = SecretStr("")
    ADZUNA_BASE_URL: str = "https://api.adzuna.com/v1/api"
    # Free-tier keys allow a limited number of calls per minute; stay well under it.
    ADZUNA_MIN_SECONDS_BETWEEN_CALLS: float = Field(default=3.0, ge=0)
    ADZUNA_MAX_PAGES_PER_RUN: int = Field(default=20, ge=1, le=200)

    # Curriculum uploads.
    CURRICULUM_MAX_BYTES: int = Field(default=15 * 1024 * 1024, ge=1024)
    CURRICULUM_MAX_PAGES: int = Field(default=300, ge=1)

    # Analytics defaults.
    ANALYTICS_DEFAULT_WINDOW_MONTHS: int = Field(default=6, ge=1, le=60)
    # Below this many postings in a window, demand-based numbers are flagged as low-sample.
    ANALYTICS_MIN_POSTINGS: int = Field(default=30, ge=1)

    # Demand forecasting (Phase 6; docs/forecasting.md). A skill is forecast only from at least
    # FORECAST_MIN_HISTORY_MONTHS consecutive months with FORECAST_MIN_POSTINGS+ postings, and
    # published only if its holdout sMAPE (percent, 0-200) is at most FORECAST_MAX_SMAPE.
    FORECAST_MIN_HISTORY_MONTHS: int = Field(default=18, ge=16, le=60)
    FORECAST_MIN_POSTINGS: int = Field(default=30, ge=1)
    FORECAST_MAX_SMAPE: float = Field(default=30.0, gt=0, le=200)
    # Weekly recompute by the scheduler. It reads the stored demand series only: it never
    # calls Adzuna or any other external service.
    FORECAST_SCHEDULE_ENABLED: bool = True
    # Weight of forecast growth in role roadmap priorities (owner decision 2026-12-06).
    FORECAST_GROWTH_WEIGHT: float = Field(default=0.5, ge=0, le=2)

    # Career assistant (Phase 6; docs/assistant.md). Budgets are per UTC day.
    ASSISTANT_MODEL: str = "claude-sonnet-5-5"
    ASSISTANT_USER_DAILY_MESSAGES: int = Field(default=20, ge=1)
    ASSISTANT_USER_DAILY_TOKENS: int = Field(default=150_000, ge=1000)
    # One request may use at most this many tokens across all model calls; it is also the
    # size reserved up front, so concurrent requests cannot overspend a budget.
    ASSISTANT_REQUEST_TOKEN_CAP: int = Field(default=16_000, ge=2000)
    ASSISTANT_MAX_OUTPUT_TOKENS: int = Field(default=2000, ge=256)
    ASSISTANT_MAX_TOOL_CALLS: int = Field(default=6, ge=0, le=20)
    ASSISTANT_MAX_TURNS: int = Field(default=5, ge=1, le=10)
    ASSISTANT_MAX_QUESTION_CHARS: int = Field(default=2000, ge=50, le=10_000)
    ASSISTANT_HISTORY_MESSAGES: int = Field(default=6, ge=0, le=20)
    # Global daily spend ceiling across all users, in US dollars. Must be positive: there is
    # no "unlimited". Prices are per million tokens and must be kept in line with the model's
    # published price; the default Sonnet prices were checked on 2026-11-03.
    ASSISTANT_GLOBAL_DAILY_BUDGET_USD: float = Field(default=5.0, gt=0)
    ASSISTANT_PRICE_INPUT_PER_MTOK: float = Field(default=2.0, ge=0)
    ASSISTANT_PRICE_OUTPUT_PER_MTOK: float = Field(default=10.0, ge=0)
    ASSISTANT_TIMEOUT_SECONDS: float = Field(default=90.0, gt=0, le=600)
    # Deterministic provider for isolated tests and browser E2E only (ENV=test).
    ASSISTANT_MOCK: bool = False

    @property
    def assistant_enabled(self) -> bool:
        return bool(self.ANTHROPIC_API_KEY.get_secret_value()) or (
            self.ENV == "test" and self.ASSISTANT_MOCK
        )

    @property
    def adzuna_enabled(self) -> bool:
        return bool(self.ADZUNA_APP_ID and self.ADZUNA_APP_KEY.get_secret_value())

    @property
    def google_auth_enabled(self) -> bool:
        return bool(self.FIREBASE_PROJECT_ID.strip())

    @field_validator("CORS_ORIGINS", "TRUSTED_PROXIES", mode="before")
    @classmethod
    def _split_origins(cls, value: object) -> object:
        if isinstance(value, str):
            return [origin.strip() for origin in value.split(",") if origin.strip()]
        return value

    @field_validator("CORS_ORIGINS")
    @classmethod
    def _no_wildcard_origin(cls, value: list[str]) -> list[str]:
        # The API uses credentialed requests (cookies), which must never be combined with "*".
        if "*" in value:
            raise ValueError("CORS_ORIGINS must list explicit origins; '*' is not allowed")
        return value

    @model_validator(mode="after")
    def _production_requirements(self) -> "Settings":
        if self.COWORK_AI_MOCK_SCENARIO is not None and self.ENV != "test":
            raise ValueError("COWORK_AI_MOCK_SCENARIO is only available when ENV=test")
        if self.ASSISTANT_MOCK and self.ENV != "test":
            raise ValueError("ASSISTANT_MOCK is only available when ENV=test")
        if self.ENV == "production":
            if len(self.JWT_SECRET.get_secret_value()) < MIN_JWT_SECRET_LENGTH:
                raise ValueError(
                    f"JWT_SECRET must be set to at least {MIN_JWT_SECRET_LENGTH} characters "
                    "in production"
                )
            if any(o.startswith("http://") and "localhost" not in o for o in self.CORS_ORIGINS):
                raise ValueError("Production CORS_ORIGINS must use https")
            if not self.COOKIE_SECURE:
                raise ValueError("COOKIE_SECURE cannot be turned off in production")
            if self.EMBEDDING_BACKEND != "fastembed":
                raise ValueError("EMBEDDING_BACKEND must be fastembed in production")
        elif len(self.JWT_SECRET.get_secret_value()) < MIN_JWT_SECRET_LENGTH:
            # Development and tests only: a random per-process secret, so the app runs without
            # configuration. Tokens do not survive a restart; the app logs a warning at startup.
            self.JWT_SECRET = SecretStr(secrets.token_urlsafe(48))
            self._generated_jwt_secret = True
        for name in RATE_LIMIT_SETTINGS:
            parse_rate(getattr(self, name))
        return self

    _generated_jwt_secret: bool = PrivateAttr(default=False)

    @property
    def jwt_secret_generated(self) -> bool:
        return self._generated_jwt_secret

    @property
    def is_production(self) -> bool:
        return self.ENV == "production"


@lru_cache
def get_settings() -> Settings:
    return Settings()
