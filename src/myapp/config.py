"""Typed settings for the service, model client and ingestion, from the environment."""

from datetime import date
from pathlib import Path
from typing import Annotated, Literal, Self

from pydantic import (
    Field,
    HttpUrl,
    SecretStr,
    StringConstraints,
    field_validator,
    model_validator,
)
from pydantic_settings import BaseSettings, SettingsConfigDict


class ModelSettings(BaseSettings):
    """Where the language model runs and how the service talks to it.

    Every field is read from an ``LLM_``-prefixed environment variable (or ``.env``),
    so switching between a local Ollama container, a vLLM server and a hosted
    OpenAI-compatible API is a configuration change, not a code change.
    """

    model_config = SettingsConfigDict(
        env_prefix="LLM_",
        env_file=".env",
        env_file_encoding="utf-8",
        str_strip_whitespace=True,
        extra="ignore",
    )

    # "echo" needs no server (tests, CI, first local run); "openai" calls any
    # OpenAI-compatible /chat/completions endpoint (Ollama, vLLM, hosted APIs).
    provider: Literal["echo", "openai"] = "echo"
    base_url: HttpUrl = HttpUrl("http://localhost:11434/v1")
    model: str = Field(default="qwen2.5:1.5b-instruct", min_length=1)
    api_key: SecretStr | None = None
    timeout_s: float = Field(default=120.0, gt=0)  # the whole call, retries included
    connect_timeout_s: float = Field(default=5.0, gt=0)
    max_retries: int = Field(default=3, ge=0, le=5)  # covers a ~3 s llm restart
    retry_max_wait_s: float = Field(default=10.0, gt=0)  # longer Retry-After: give up
    max_tokens: int = Field(default=512, gt=0)
    temperature: float = Field(default=0.0, ge=0.0, le=2.0)

    # A bigger model tried first, such as the class Qwen 14B on a GPU, which is only
    # up when the instructors run it. On any failure the answer comes from the model
    # above, and the primary is skipped for primary_cooldown_s (#57, cause 4).
    primary_base_url: HttpUrl | None = None
    primary_model: str = Field(default="Qwen/Qwen2.5-14B-Instruct-AWQ", min_length=1)
    primary_timeout_s: float = Field(default=60.0, gt=0)
    primary_connect_timeout_s: float = Field(default=2.0, gt=0)
    primary_cooldown_s: float = Field(default=60.0, ge=0)

    # Read by the model server container, not by the app process: they live here
    # so the whole stack is configured from one documented set of variables.
    device: Literal["cpu", "cuda", "auto"] = "cpu"
    cache_dir: Path = Path("/models")


class Settings(BaseSettings):
    """Service settings, read from APP_-prefixed variables."""

    model_config = SettingsConfigDict(
        env_prefix="APP_",
        env_file=".env",
        env_file_encoding="utf-8",
        str_strip_whitespace=True,
        extra="ignore",
        hide_input_in_errors=True,  # a rejected key must not land in the logs
    )
    name: str = Field(default="assignment-for-6700", min_length=1)
    environment: Literal["development", "production"] = "development"
    debug: bool = False
    llm: ModelSettings = Field(default_factory=ModelSettings)
    admin_api_key: SecretStr | None = None  # unset turns /admin off (404)
    rate_limit_ask_per_minute: int = Field(default=10, ge=1)  # per client address
    rate_limit_retrieve_per_minute: int = Field(default=30, ge=1)
    log_json: bool = True  # one JSON object per line; false for plain text locally
    log_level: Literal["DEBUG", "INFO", "WARNING", "ERROR"] = "INFO"

    @field_validator("admin_api_key", mode="before")
    @classmethod
    def check_admin_key(cls, value: object) -> object:
        """Treat a blank APP_ADMIN_API_KEY as unset and refuse a guessable one."""
        if isinstance(value, str):
            if not value.strip():
                return None
            if len(value.strip()) < 32:  # secrets.token_urlsafe(32) gives 43
                raise ValueError("APP_ADMIN_API_KEY must be at least 32 characters")
        return value

    @model_validator(mode="after")
    def reject_debug_in_production(self) -> Self:
        """Reject debug mode in production before the app starts."""
        if self.environment == "production" and self.debug:
            raise ValueError("APP_DEBUG must be false in production")
        return self

    @model_validator(mode="after")
    def reject_echo_model_in_production(self) -> Self:
        """Refuse to serve the placeholder echo model in production."""
        if self.environment == "production" and self.llm.provider == "echo":
            raise ValueError("LLM_PROVIDER must not be 'echo' in production")
        return self


CfrPart = Annotated[str, StringConstraints(pattern=r"^\d+ CFR \d+[a-z]?$")]


class IngestSettings(BaseSettings):
    """Ingestion settings, read from INGEST_-prefixed variables."""

    model_config = SettingsConfigDict(
        env_prefix="INGEST_",
        env_file=".env",
        env_file_encoding="utf-8",
        str_strip_whitespace=True,
        extra="ignore",
    )
    data_dir: Path = Path("data")  # bind-mounted at /data on the instance
    ecfr_base_url: HttpUrl = HttpUrl("https://www.ecfr.gov")
    ecfr_parts: list[CfrPart] = Field(  # JSON list in the environment
        # The indexed parts: nonimmigrant classes, and the J-1 program (#57, cause 2).
        default=["8 CFR 214", "22 CFR 62"],
        min_length=1,
    )
    federal_register_base_url: HttpUrl = HttpUrl(
        "https://www.federalregister.gov/api/v1"
    )
    federal_register_since: date = date(2020, 1, 1)  # first backfill only
    ecfr_since: date = date(2020, 1, 1)  # history window start; one per amendment
    user_agent: str = Field(
        default="dsan6700-ingest (Georgetown DSAN student project)", min_length=1
    )
    request_timeout_s: float = Field(default=30.0, gt=0)
    min_request_interval_s: float = Field(default=1.0, ge=0)  # per-host politeness
    max_retries: int = Field(default=3, ge=0, le=10)

    @model_validator(mode="after")
    def reject_duplicate_parts(self) -> Self:
        """Refuse a list of eCFR parts that names one twice."""
        if len(set(self.ecfr_parts)) != len(self.ecfr_parts):
            raise ValueError("INGEST_ECFR_PARTS has duplicates")
        return self
