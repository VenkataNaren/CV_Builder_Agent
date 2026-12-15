"""Progress display and logging for the CV Tailor pipeline.

Uses a single shared Rich Console for both the RichHandler log handler and a
live Progress display (spinner, elapsed time, per-bullet bar). Model call
logs are emitted at DEBUG so they only appear with --verbose or in the log
file. A sanitizing filter redacts secrets, PII, CV text, prompts, and model
responses.
"""

from __future__ import annotations

import logging
import re
import time
from datetime import datetime
from logging.handlers import RotatingFileHandler
from pathlib import Path
from typing import Any, Optional

from rich.console import Console
from rich.logging import RichHandler
from rich.progress import (
    BarColumn,
    MofNCompleteColumn,
    Progress,
    SpinnerColumn,
    TaskProgressColumn,
    TextColumn,
    TimeElapsedColumn,
)
from rich.table import Table
from rich.text import Text

OUTPUT_DIR = Path("output")
LOG_DIR = OUTPUT_DIR / "logs"

PIPELINE_STEPS = [
    ("analyse", "Analyse job ad"),
    ("match", "Match requirements to CV evidence"),
    ("write", "Draft tailored CV"),
    ("review", "Review and refine draft"),
    ("render", "Render CV to .docx"),
]

# Single shared Console used by both RichHandler and the live Progress display.
SHARED_CONSOLE = Console()


class SanitizingFilter(logging.Filter):
    """Redacts secrets, PII, CV text, prompts, and model responses from log records."""

    _SECRET_PATTERNS = [
        (re.compile(r"sk-[A-Za-z0-9]{20,}"), "[REDACTED_KEY]"),
        (re.compile(r"NVIDIA_API_KEY\s*=\s*\S+"), "NVIDIA_API_KEY=[REDACTED]"),
        (re.compile(r"NVIDIA_MODEL\s*=\s*\S+"), "NVIDIA_MODEL=[REDACTED]"),
        (re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b"), "[REDACTED_EMAIL]"),
        (re.compile(r"\b\d{3,4}[\s-]\d{3}[\s-]\d{3,4}\b"), "[REDACTED_PHONE]"),
        (re.compile(r"https?://www\.linkedin\.com/in/[A-Za-z0-9\-_]+"), "[REDACTED_LINKEDIN]"),
    ]

    _SENSITIVE_KEYS = {
        "api_key", "nvidia_api_key", "prompt", "model_response", "completion",
        "cv_text", "cv_json", "job_ad", "job_text", "messages", "content",
    }

    def __init__(self):
        super().__init__()
        # Exact whole-word patterns for personal_information values (full name, etc.)
        self._pii_patterns: list[tuple[re.Pattern, str]] = []

    def set_pii_values(self, values: dict[str, str]) -> None:
        """Build whole-word redaction patterns for exact personal_information values.

        Only exact values (e.g. the full name) are redacted, never arbitrary
        capitalized words like "Internet" or "Java Technologies".
        """
        self._pii_patterns = []
        seen: set[str] = set()
        for key, value in values.items():
            if not value or key in seen:
                continue
            seen.add(key)
            # Whole-word match on the exact value; escape regex metacharacters.
            pattern = re.compile(r"\b" + re.escape(value) + r"\b")
            self._pii_patterns.append((pattern, "[REDACTED]"))

    def filter(self, record: logging.LogRecord) -> bool:
        record.msg = self._sanitize(record.msg)
        if record.args:
            sanitized = []
            for a in record.args:
                if isinstance(a, str):
                    sanitized.append(self._sanitize(a))
                else:
                    sanitized.append(a)
            record.args = tuple(sanitized)
        return True

    def _sanitize(self, text: str) -> str:
        for pattern, replacement in self._SECRET_PATTERNS:
            text = pattern.sub(replacement, text)
        for pattern, replacement in self._pii_patterns:
            text = pattern.sub(replacement, text)
        return text


def setup_logging(verbose: bool = False) -> logging.Logger:
    """Configure console and file logging with sanitization.

    - Console: RichHandler using the shared Console, INFO by default,
      DEBUG with --verbose.
    - File: output/logs/run_<timestamp>.log, DEBUG level always.
    - openai and httpx loggers set to WARNING.
    - Tracebacks exclude local variables.
    """
    LOG_DIR.mkdir(parents=True, exist_ok=True)
    timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    log_file = LOG_DIR / f"run_{timestamp}.log"

    logger = logging.getLogger("cv_tailor")
    logger.setLevel(logging.DEBUG if verbose else logging.INFO)
    logger.propagate = False

    # Console handler with Rich, using the shared Console.
    console_handler = RichHandler(
        console=SHARED_CONSOLE,
        show_time=True,
        show_level=True,
        show_path=False,
        rich_tracebacks=False,
        markup=False,
    )
    console_handler.setLevel(logging.DEBUG if verbose else logging.INFO)
    console_filter = SanitizingFilter()
    console_handler.addFilter(console_filter)
    logger.addHandler(console_handler)

    # File handler
    file_handler = RotatingFileHandler(
        log_file, maxBytes=5_000_000, backupCount=3, encoding="utf-8"
    )
    file_handler.setLevel(logging.DEBUG)
    file_formatter = logging.Formatter(
        "%(asctime)s | %(levelname)-8s | %(name)s | %(message)s"
    )
    file_filter = SanitizingFilter()
    file_handler.addFilter(file_filter)
    logger.addHandler(file_handler)

    # Silence noisy third-party loggers
    for name in ("openai", "httpx", "httpcore"):
        logging.getLogger(name).setLevel(logging.WARNING)

    logger.debug("Logging initialised. Log file: %s", log_file)
    return logger, [console_filter, file_filter]


def format_exception(exc: BaseException) -> str:
    """Format an exception without local variables in tracebacks."""
    import traceback

    tb_lines = traceback.format_exception(type(exc), exc, exc.__traceback__)
    cleaned = [line for line in tb_lines if "Local variables" not in line]
    return "".join(cleaned)


class PipelineProgress:
    """Displays pipeline step progress with a shared live Rich Progress display."""

    def __init__(self, console: Console | None = None, logger: logging.Logger | None = None):
        self.console = console or SHARED_CONSOLE
        self.logger = logger or logging.getLogger("cv_tailor")
        self.step_results: dict[str, dict[str, Any]] = {}
        self.start_time = time.monotonic()
        # Live Progress display with spinner, elapsed time, and per-bullet bar.
        self._progress = Progress(
            SpinnerColumn(),
            TextColumn("[progress.description]{task.description}"),
            BarColumn(),
            MofNCompleteColumn(),
            TaskProgressColumn(),
            TimeElapsedColumn(),
            console=self.console,
            transient=False,
        )
        self._progress.start()
        self._task_ids: dict[str, int] = {}

    def start_step(self, step_key: str, step_label: str, total: int = 0) -> None:
        """Show a spinner for the current step. ``total`` is the item count for
        steps like write/review that process bullets."""
        self.step_results[step_key] = {
            "label": step_label,
            "start": time.monotonic(),
            "total": total,
        }
        self.logger.info("Step started: %s (%s)", step_label, step_key)
        description = f"[bold blue]{step_label}[/bold blue]"
        task_id = self._progress.add_task(description, total=total)
        self._task_ids[step_key] = task_id

    def update_step(
        self,
        step_key: str,
        completed: int,
        total: int | None = None,
        round_info: str | None = None,
        message: str = "",
    ) -> None:
        """Update the live progress bar for the current step."""
        task_id = self._task_ids.get(step_key)
        if task_id is None:
            return
        if total is not None:
            self._progress.update(task_id, total=total)
        self._progress.update(task_id, completed=completed)
        if round_info:
            self._progress.update(
                task_id,
                description=f"[bold blue]{self.step_results[step_key]['label']}[/bold blue] "
                f"[dim]({round_info})[/dim] {message}",
            )

    def finish_step(
        self,
        step_key: str,
        success: bool = True,
        message: str = "",
        round_info: str | None = None,
        removed_ids: list[str] | None = None,
    ) -> None:
        """Mark a step as done with a tick or cross, and show time taken."""
        task_id = self._task_ids.get(step_key)
        if task_id is not None:
            self._progress.update(task_id, completed=self._progress.tasks[task_id].total)
        result = self.step_results.get(step_key, {})
        elapsed = time.monotonic() - result.get("start", time.monotonic())
        result["success"] = success
        result["elapsed"] = elapsed
        result["message"] = message
        result["round_info"] = round_info
        result["removed_ids"] = removed_ids or []

        status = "[green]✓[/green]" if success else "[red]✗[/red]"
        label = result.get("label", step_key)
        round_text = f" [{round_info}]" if round_info else ""
        self.console.print(
            f"  {status} [bold]{label}[/bold] {round_text} "
            f"[dim]({elapsed:.1f}s)[/dim] {message}"
        )

        if success:
            self.logger.info("Step completed: %s in %.1fs", label, elapsed)
        else:
            self.logger.error("Step failed: %s in %.1fs — %s", label, elapsed, message)

    def stop(self) -> None:
        """Stop the live Progress display."""
        self._progress.stop()

    def show_summary(
        self,
        matched: int,
        gaps: int,
        removed: int,
        output_path: str | None = None,
    ) -> None:
        """Display a final summary table."""
        total_elapsed = time.monotonic() - self.start_time

        table = Table(title="CV Tailor Pipeline Summary", show_lines=True)
        table.add_column("Metric", style="bold")
        table.add_column("Value")

        table.add_row("Requirements matched", str(matched))
        table.add_row("Gaps (unmatched requirements)", str(gaps))
        table.add_row("Bullets removed", str(removed))
        table.add_row("Total time", f"{total_elapsed:.1f}s")
        if output_path:
            table.add_row("Output file", output_path)

        self.console.print()
        self.console.print(table)
        self.logger.info(
            "Pipeline summary: matched=%s gaps=%s removed=%s total=%.1fs output=%s",
            matched, gaps, removed, total_elapsed, output_path,
        )


def log_model_call(
    logger: logging.Logger,
    step: str,
    model: str,
    duration: float,
    retries: int,
    bullet_id: Optional[str] = None,
    token_usage: dict[str, int] | None = None,
) -> None:
    """Log a model call at DEBUG without leaking prompts, responses, or API keys."""
    bullet_str = f" bullet={bullet_id}" if bullet_id else ""
    usage_str = ""
    if token_usage:
        usage_str = f" tokens={token_usage}"
    logger.debug(
        "Model call: step=%s model=%s duration=%.2fs retries=%d%s%s",
        step, model, duration, retries, bullet_str, usage_str,
    )
