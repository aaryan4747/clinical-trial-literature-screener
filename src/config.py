"""Configuration, secret redaction, and resilient Gemini LLM client utilities."""

from __future__ import annotations

import json
import logging
import os
import re
import time
from functools import lru_cache
from pathlib import Path
from typing import Any, TypeVar

from google import genai
from google.genai import errors as genai_errors
from google.genai import types
from pydantic import BaseModel, Field
from pydantic_settings import BaseSettings, SettingsConfigDict

logger = logging.getLogger(__name__)

T = TypeVar("T", bound=BaseModel)

# Patterns to scrub from logs and LangSmith traces so secrets never leak.
_SECRET_PATTERNS = [
    re.compile(r"(AIza[0-9A-Za-z\-_]{20,})"),
    re.compile(r"(AQ\.[0-9A-Za-z\-_\.]{20,})"),
    re.compile(r"(lsv2_[0-9A-Za-z\-_]{16,})"),
    re.compile(r"(ya29\.[0-9A-Za-z\-_\.]{20,})"),
    re.compile(r"(Bearer\s+[0-9A-Za-z\-_\.]{16,})", re.IGNORECASE),
]


class Settings(BaseSettings):
    """Application settings loaded from environment variables / .env file."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    # Gemini LLM
    gemini_api_key: str = Field(default="", alias="GEMINI_API_KEY")
    gemini_model: str = Field(default="gemini-3.1-flash-lite", alias="GEMINI_MODEL")
    gemini_fallback_model: str = Field(
        default="gemini-3.5-flash-lite", alias="GEMINI_FALLBACK_MODEL"
    )

    # LangSmith observability
    langsmith_tracing: bool = Field(default=False, alias="LANGSMITH_TRACING")
    langsmith_endpoint: str = Field(
        default="https://api.smith.langchain.com", alias="LANGSMITH_ENDPOINT"
    )
    langsmith_api_key: str = Field(default="", alias="LANGSMITH_API_KEY")
    langsmith_project: str = Field(
        default="clinical-trial-screener", alias="LANGSMITH_PROJECT"
    )

    # PubMed E-utilities
    ncbi_email: str = Field(default="researcher@example.com", alias="NCBI_EMAIL")
    ncbi_api_key: str = Field(default="", alias="NCBI_API_KEY")
    pubmed_max_results: int = Field(default=8, alias="PUBMED_MAX_RESULTS", ge=1, le=25)
    pubmed_recent_years: int = Field(default=5, alias="PUBMED_RECENT_YEARS", ge=1, le=20)

    # Local RAG
    embedding_model: str = Field(default="all-MiniLM-L6-v2", alias="EMBEDDING_MODEL")
    synthetic_data_path: Path = Field(
        default=Path("data/synthetic_clinical_abstracts.json"),
        alias="SYNTHETIC_DATA_PATH",
    )
    rag_top_k: int = Field(default=8, alias="RAG_TOP_K", ge=1, le=50)

    # Reliability & Orchestration Bounds
    request_timeout_seconds: float = Field(
        default=30.0, alias="REQUEST_TIMEOUT_SECONDS", ge=1.0, le=120.0
    )
    max_api_retries: int = Field(default=3, alias="MAX_API_RETRIES", ge=1, le=5)
    retry_backoff_base_seconds: float = Field(
        default=1.5, alias="RETRY_BACKOFF_BASE_SECONDS", ge=0.1, le=10.0
    )
    max_critic_revisions: int = Field(
        default=2, alias="MAX_CRITIC_REVISIONS", ge=0, le=5
    )

    # Gmail OAuth delivery
    gmail_credentials_path: Path = Field(
        default=Path("secrets/credentials.json"), alias="GMAIL_CREDENTIALS_PATH"
    )
    gmail_token_path: Path = Field(
        default=Path("secrets/token.json"), alias="GMAIL_TOKEN_PATH"
    )
    default_recipient_email: str = Field(default="", alias="DEFAULT_RECIPIENT_EMAIL")
    delivery_ledger_path: Path = Field(
        default=Path("data/delivery_ledger.json"), alias="DELIVERY_LEDGER_PATH"
    )

    def configure_langsmith_env(self) -> None:
        """Export LangSmith env vars only when tracing is enabled and a key exists."""
        if self.langsmith_tracing and self.langsmith_api_key:
            os.environ["LANGSMITH_TRACING"] = "true"
            os.environ["LANGSMITH_ENDPOINT"] = self.langsmith_endpoint
            os.environ["LANGSMITH_API_KEY"] = self.langsmith_api_key
            os.environ["LANGSMITH_PROJECT"] = self.langsmith_project
        else:
            os.environ["LANGSMITH_TRACING"] = "false"


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """Return cached Settings instance."""
    settings = Settings()
    settings.configure_langsmith_env()
    return settings


def redact_secrets(text: str) -> str:
    """Scrub API keys and OAuth tokens from any log or trace string."""
    cleaned = text
    for pattern in _SECRET_PATTERNS:
        cleaned = pattern.sub("[REDACTED]", cleaned)
    return cleaned


# --- Custom Error Hierarchy (distinguishes transient vs permanent failures) ---


class AppError(Exception):
    """Base application error."""


class InvalidInputError(AppError):
    """Raised when user input or request parameters are invalid (do NOT retry)."""


class AuthenticationError(AppError):
    """Raised on bad or missing API credentials (do NOT retry)."""


class TransientAPIError(AppError):
    """Raised on timeouts, rate limits (429), or 5xx server failures (retryable)."""


class StructuredOutputError(AppError):
    """Raised when an LLM response fails Pydantic schema validation."""


def classify_genai_error(exc: Exception) -> AppError:
    """Classify a google-genai SDK exception into permanent vs transient."""
    msg = redact_secrets(str(exc))
    code = getattr(exc, "status_code", None) or getattr(exc, "code", None)
    if code is not None or isinstance(exc, genai_errors.APIError):
        if code in (401, 403):
            return AuthenticationError(f"Gemini authentication failed ({code}): {msg}")
        if code == 400:
            return InvalidInputError(f"Gemini rejected invalid request (400): {msg}")
        if code in (408, 429, 500, 502, 503, 504):
            return TransientAPIError(f"Transient Gemini API error ({code}): {msg}")
    if isinstance(exc, (TimeoutError, ConnectionError)) or "Timeout" in type(exc).__name__:
        return TransientAPIError(f"Network/timeout error calling Gemini: {msg}")
    return TransientAPIError(f"Unexpected Gemini error: {msg}")


class GeminiStructuredClient:
    """Thin wrapper around google-genai Interactions API with structured output & retries."""

    def __init__(self, settings: Settings | None = None) -> None:
        self.settings = settings or get_settings()
        if not self.settings.gemini_api_key:
            raise AuthenticationError(
                "GEMINI_API_KEY is not set. Add it to your .env file."
            )
        self._client = genai.Client(
            api_key=self.settings.gemini_api_key,
            http_options=types.HttpOptions(
                retry_options=types.HttpRetryOptions(attempts=1)
            ),
        )

    def generate_structured(
        self,
        *,
        system_instruction: str,
        user_input: str,
        response_model: type[T],
        temperature: float = 0.0,
    ) -> tuple[T, dict[str, Any]]:
        """Call Gemini Interactions API and validate JSON output into `response_model`.

        Returns (parsed_model, telemetry_dict) with retry count, latency, and token usage.
        """
        schema = response_model.model_json_schema()
        attempts = 0
        last_error: Exception | None = None
        start = time.monotonic()

        while attempts < self.settings.max_api_retries:
            attempts += 1
            active_model = self.settings.gemini_model
            if (
                attempts % 2 == 0
                and self.settings.gemini_fallback_model
                and self.settings.gemini_fallback_model != self.settings.gemini_model
            ):
                active_model = self.settings.gemini_fallback_model
                logger.warning(
                    "Switching to fallback Gemini model '%s' on retry attempt %d.",
                    active_model,
                    attempts,
                )
            try:
                interaction = self._client.interactions.create(
                    model=active_model,
                    system_instruction=system_instruction,
                    input=user_input,
                    response_format={
                        "type": "text",
                        "mime_type": "application/json",
                        "schema_": schema,
                    },
                    generation_config={"temperature": temperature},
                    timeout=self.settings.request_timeout_seconds,
                    store=False,
                )
                raw_text = interaction.output_text
                if not raw_text:
                    raise StructuredOutputError("Gemini returned empty output_text.")

                parsed = response_model.model_validate_json(raw_text)
                usage = getattr(interaction, "usage", None)
                telemetry = {
                    "model": active_model,
                    "attempts": attempts,
                    "duration_ms": round((time.monotonic() - start) * 1000, 1),
                    "usage": usage.model_dump() if hasattr(usage, "model_dump") else str(usage),
                }
                return parsed, telemetry

            except (AuthenticationError, InvalidInputError):
                # Never retry permanent errors
                raise
            except (json.JSONDecodeError, ValueError, StructuredOutputError) as exc:
                last_error = StructuredOutputError(
                    f"Output validation failed on attempt {attempts}: {redact_secrets(str(exc))}"
                )
            except Exception as exc:
                classified = classify_genai_error(exc)
                if isinstance(classified, (AuthenticationError, InvalidInputError)):
                    raise classified from exc
                last_error = classified

            if attempts < self.settings.max_api_retries:
                backoff = self.settings.retry_backoff_base_seconds * (2 ** (attempts - 1))
                logger.warning(
                    "Transient LLM failure (attempt %d/%d). Retrying in %.1fs: %s",
                    attempts,
                    self.settings.max_api_retries,
                    backoff,
                    redact_secrets(str(last_error)),
                )
                time.sleep(backoff)

        raise TransientAPIError(
            f"Exhausted {self.settings.max_api_retries} retries: {redact_secrets(str(last_error))}"
        )
