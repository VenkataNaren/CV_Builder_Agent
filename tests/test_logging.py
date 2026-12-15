"""Tests for logging sanitization — secrets and PII never appear in logs."""

from __future__ import annotations

import logging

from cv_tailor.progress import SanitizingFilter


def test_sanitizing_filter_redacts_api_key():
    """An NVIDIA API key is never written to logs."""
    f = SanitizingFilter()
    record = logging.LogRecord(
        name="cv_tailor.llm", level=logging.INFO, pathname="", lineno=0,
        msg="Model call with key sk-nvidia1234567890abcdef and model nemotron",
        args=(), exc_info=None,
    )
    f.filter(record)
    msg = record.getMessage()
    assert "sk-nvidia1234567890abcdef" not in msg
    assert "[REDACTED_KEY]" in msg
    assert "nemotron" in msg  # model name is not secret


def test_sanitizing_filter_redacts_env_values():
    """NVIDIA_API_KEY and NVIDIA_MODEL env assignments are redacted."""
    f = SanitizingFilter()
    record = logging.LogRecord(
        name="cv_tailor", level=logging.DEBUG, pathname="", lineno=0,
        msg="Loaded NVIDIA_API_KEY=secret123 NVIDIA_MODEL=nemotron from .env",
        args=(), exc_info=None,
    )
    f.filter(record)
    msg = record.getMessage()
    assert "secret123" not in msg
    assert "NVIDIA_API_KEY=[REDACTED]" in msg


def test_sanitizing_filter_redacts_contact_details():
    """Name, email, phone, and LinkedIn are redacted from log messages."""
    f = SanitizingFilter()
    f.set_pii_values({
        "full_name": "Jane Doe",
        "email": "jane.doe@example.com",
        "phone": "0123 456 789",
        "linkedin": "https://www.linkedin.com/in/janedoe/",
    })
    record = logging.LogRecord(
        name="cv_tailor.write", level=logging.INFO, pathname="", lineno=0,
        msg=(
            "Contact Jane Doe at jane.doe@example.com or 0123 456 789. "
            "LinkedIn: https://www.linkedin.com/in/janedoe/"
        ),
        args=(), exc_info=None,
    )
    f.filter(record)
    msg = record.getMessage()
    assert "Jane Doe" not in msg
    assert "jane.doe@example.com" not in msg
    assert "0123 456 789" not in msg
    assert "linkedin.com/in/janedoe" not in msg
    assert "[REDACTED]" in msg
    assert "[REDACTED_EMAIL]" in msg
    assert "[REDACTED_PHONE]" in msg
    assert "[REDACTED_LINKEDIN]" in msg


def test_sanitizing_filter_redacts_cv_text():
    """CV content with PII is not logged verbatim."""
    f = SanitizingFilter()
    f.set_pii_values({"full_name": "John Smith"})
    record = logging.LogRecord(
        name="cv_tailor.match", level=logging.DEBUG, pathname="", lineno=0,
        msg="CV evidence from John Smith at Accenture: Built backend services.",
        args=(), exc_info=None,
    )
    f.filter(record)
    msg = record.getMessage()
    assert "John Smith" not in msg
    assert "[REDACTED]" in msg


def test_sanitizing_filter_redacts_prompts_and_responses():
    """Prompts and model responses are not logged by the LLM module.

    The llm.py log_model_call only logs step, model, duration, retries, and
    token usage — never the actual prompt or response content.
    """
    import io

    # Capture what log_model_call would output
    stream = io.StringIO()
    handler = logging.StreamHandler(stream)
    handler.addFilter(SanitizingFilter())
    test_logger = logging.getLogger("cv_tailor.test_sanitize")
    test_logger.addHandler(handler)
    test_logger.setLevel(logging.DEBUG)

    from cv_tailor.progress import log_model_call

    log_model_call(
        test_logger,
        step="analyse",
        model="nemotron",
        duration=1.5,
        retries=0,
        token_usage={"prompt": 100, "completion": 50, "total": 150},
    )

    output = stream.getvalue()
    # Metadata is present
    assert "analyse" in output
    assert "nemotron" in output
    # Prompts and responses are never included
    assert "You are analysing" not in output
    assert "matches:" not in output
    assert "Response:" not in output


def test_format_exception_excludes_locals():
    """Exception formatting excludes local variables."""
    from cv_tailor.progress import format_exception

    try:
        raise ValueError("test error")
    except ValueError as exc:
        formatted = format_exception(exc)
    assert "Local variables" not in formatted
    assert "ValueError" in formatted
    assert "test error" in formatted
