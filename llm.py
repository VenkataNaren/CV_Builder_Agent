"""LLM client for the CV Tailor CLI.

This is the only module in the project that calls a language model.
It uses the OpenAI SDK pointed at NVIDIA's API base URL.

Design rules (from AGENTS.md):
- No agent frameworks: plain OpenAI SDK only.
- All model configuration (key, model name) comes from .env at runtime.
- Timeouts and retries are configured on the client.
- A helper returns Pydantic-validated objects from JSON replies.
- A small connection test verifies connectivity before real work.
"""

from __future__ import annotations

import json
import logging
import os
import time
from typing import Type, TypeVar

from dotenv import load_dotenv
from openai import APIConnectionError, APITimeoutError, OpenAI, RateLimitError
from pydantic import BaseModel, ValidationError

from cv_tailor.progress import log_model_call

logger = logging.getLogger("cv_tailor.llm")

# Load environment variables from .env at runtime. This module never reads or
# prints the .env file contents directly.
load_dotenv()

NVIDIA_API_KEY = os.getenv("NVIDIA_API_KEY")
NVIDIA_MODEL = os.getenv("NVIDIA_MODEL")

BASE_URL = "https://integrate.api.nvidia.com/v1"

# Client-level timeouts. The OpenAI SDK's internal retries are disabled
# (max_retries=0); llm.py handles application-level retries explicitly so each
# attempt can be logged.
REQUEST_TIMEOUT = 60.0
MAX_RETRIES = 0
MAX_LLM_RETRIES = 3
RETRY_BACKOFF_BASE = 1.0  # seconds

T = TypeVar("T", bound=BaseModel)


def _sleep_on_ratelimit(exc: Exception, attempt: int) -> None:
    """Sleep before the next retry attempt.

    For RateLimitError, honor the Retry-After header when present; otherwise
    use exponential backoff (base * 2^(attempt-1)).
    """
    retry_after = None
    try:
        retry_after = getattr(exc, "retry_after", None) or getattr(
            exc, "headers", {}
        ).get("retry-after")
    except Exception:
        retry_after = None

    if retry_after is not None:
        try:
            sleep_for = float(retry_after)
        except (TypeError, ValueError):
            sleep_for = RETRY_BACKOFF_BASE * (2 ** (attempt - 1))
    else:
        sleep_for = RETRY_BACKOFF_BASE * (2 ** (attempt - 1))

    time.sleep(sleep_for)


class LLMError(RuntimeError):
    """Raised when an LLM call fails after retries or returns invalid data."""


def get_client() -> OpenAI:
    """Build and return the OpenAI client configured for NVIDIA's API.

    Raises:
        LLMError: If NVIDIA_API_KEY is missing from the environment.
    """
    if not NVIDIA_API_KEY:
        raise LLMError("NVIDIA_API_KEY is not set in .env")

    return OpenAI(
        base_url=BASE_URL,
        api_key=NVIDIA_API_KEY,
        timeout=REQUEST_TIMEOUT,
        max_retries=MAX_RETRIES,
    )


def chat_completion(
    client: OpenAI,
    messages: list[dict[str, str]],
    model: str | None = None,
    temperature: float = 0.2,
    max_tokens: int | None = None,
    step: str | None = None,
    bullet_id: str | None = None,
) -> str:
    """Request a chat completion and return the raw text content.

    Application-level retries are handled here (the SDK client has
    max_retries=0). Each attempt is logged.
    """
    model = model or NVIDIA_MODEL
    if not model:
        raise LLMError("NVIDIA_MODEL is not set in .env")

    last_exc: Exception | None = None
    for attempt in range(1, MAX_LLM_RETRIES + 1):
        start = time.monotonic()
        try:
            response = client.chat.completions.create(
                model=model,
                messages=messages,
                temperature=temperature,
                max_tokens=max_tokens,
            )
        except (APITimeoutError, APIConnectionError, RateLimitError) as exc:
            duration = time.monotonic() - start
            last_exc = exc
            logger.warning(
                "Model call failed: step=%s model=%s attempt=%d/%d duration=%.2fs error=%s",
                step, model, attempt, MAX_LLM_RETRIES, duration, type(exc).__name__,
            )
            if attempt < MAX_LLM_RETRIES:
                if isinstance(exc, RateLimitError):
                    _sleep_on_ratelimit(exc, attempt)
                else:
                    time.sleep(RETRY_BACKOFF_BASE * (2 ** (attempt - 1)))
                continue
            raise LLMError(f"LLM call failed after {MAX_LLM_RETRIES} attempts: {exc}") from exc

        duration = time.monotonic() - start
        usage = getattr(response, "usage", None)
        token_usage = None
        if usage is not None:
            token_usage = {
                "prompt": getattr(usage, "prompt_tokens", 0),
                "completion": getattr(usage, "completion_tokens", 0),
                "total": getattr(usage, "total_tokens", 0),
            }

        # Log model call without leaking prompts or responses
        log_model_call(logger, step or "unknown", model, duration, 0, bullet_id, token_usage)

        content = response.choices[0].message.content
        if not content:
            raise LLMError("LLM returned an empty response")
        return content

    raise LLMError(f"LLM call failed after {MAX_LLM_RETRIES} attempts: {last_exc}")


def parse_json_response(
    client: OpenAI,
    messages: list[dict[str, str]],
    schema: Type[T],
    model: str | None = None,
    temperature: float = 0.2,
    max_tokens: int | None = None,
    step: str | None = None,
    bullet_id: str | None = None,
) -> T:
    """Request a JSON completion and return a validated Pydantic object.

    The reply is parsed as JSON and validated against ``schema``. Any JSON
    decode or validation error is converted into an :class:`LLMError`.
    Application-level retries are handled here (the SDK client has
    max_retries=0). Each attempt is logged.
    """
    model = model or NVIDIA_MODEL
    if not model:
        raise LLMError("NVIDIA_MODEL is not set in .env")

    json_messages = list(messages)
    json_messages.append(
        {
            "role": "system",
            "content": (
                "Reply with a single valid JSON object only. "
                "No markdown code fences, no extra text before or after the JSON."
            ),
        }
    )

    last_exc: Exception | None = None
    for attempt in range(1, MAX_LLM_RETRIES + 1):
        start = time.monotonic()
        try:
            response = client.chat.completions.create(
                model=model,
                messages=json_messages,
                temperature=temperature,
                max_tokens=max_tokens,
                response_format={"type": "json_object"},
            )
        except (APITimeoutError, APIConnectionError, RateLimitError) as exc:
            duration = time.monotonic() - start
            last_exc = exc
            logger.warning(
                "Model call failed: step=%s model=%s attempt=%d/%d duration=%.2fs error=%s",
                step, model, attempt, MAX_LLM_RETRIES, duration, type(exc).__name__,
            )
            if attempt < MAX_LLM_RETRIES:
                if isinstance(exc, RateLimitError):
                    _sleep_on_ratelimit(exc, attempt)
                else:
                    time.sleep(RETRY_BACKOFF_BASE * (2 ** (attempt - 1)))
                continue
            raise LLMError(f"LLM call failed after {MAX_LLM_RETRIES} attempts: {exc}") from exc

        duration = time.monotonic() - start
        usage = getattr(response, "usage", None)
        token_usage = None
        if usage is not None:
            token_usage = {
                "prompt": getattr(usage, "prompt_tokens", 0),
                "completion": getattr(usage, "completion_tokens", 0),
                "total": getattr(usage, "total_tokens", 0),
            }

        # Log model call without leaking prompts or responses
        log_model_call(logger, step or "unknown", model, duration, 0, bullet_id, token_usage)

        content = response.choices[0].message.content
        if not content:
            raise LLMError("LLM returned an empty response")

        try:
            data = json.loads(content)
        except json.JSONDecodeError as exc:
            raise LLMError(f"LLM returned invalid JSON: {exc}") from exc

        try:
            return schema.model_validate(data)
        except ValidationError as exc:
            raise LLMError(f"LLM JSON failed schema validation: {exc}") from exc

    raise LLMError(f"LLM call failed after {MAX_LLM_RETRIES} attempts: {last_exc}")


def test_connection(client: OpenAI | None = None) -> bool:
    """Small connection test: issue a minimal completion to verify connectivity.

    Returns True when the API responds. Raises :class:`LLMError` otherwise.
    """
    client = client or get_client()
    try:
        client.chat.completions.create(
            model=NVIDIA_MODEL,
            messages=[{"role": "user", "content": "ping"}],
            max_tokens=1,
        )
        return True
    except Exception as exc:  # noqa: BLE001 - surface any connectivity failure
        raise LLMError(f"Connection test failed: {exc}") from exc


def main() -> None:
    """Run the connection test when this module is executed directly."""
    client = get_client()
    try:
        ok = test_connection(client)
    except LLMError as exc:
        print(f"CONNECTION TEST FAILED: {exc}")
        raise SystemExit(1)
    print("CONNECTION TEST OK" if ok else "CONNECTION TEST FAILED")


if __name__ == "__main__":
    main()
