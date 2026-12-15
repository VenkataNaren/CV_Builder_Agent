"""Analyse a job advertisement and save a structured summary to output/.

This module does **not** call a model directly. It delegates to :mod:`llm`,
which is the only module in the project permitted to call an LLM.

Usage:
    python -m cv_tailor.analyse <job_name>

Reads ``jobs/<job_name>.txt`` and writes ``output/<job_name>.analysis.json``.
"""

from __future__ import annotations

import sys
from pathlib import Path

from llm import LLMError, get_client, parse_json_response
from cv_tailor.schemas import JobAnalysis

JOBS_DIR = Path("jobs")
OUTPUT_DIR = Path("output")
PROMPTS_DIR = Path("prompts")


def _load_prompt(name: str) -> str:
    """Load a prompt rules file from ``prompts/``."""
    return (PROMPTS_DIR / f"{name}.md").read_text(encoding="utf-8")


def build_prompt(job_text: str) -> str:
    """Build the instruction prompt sent to the LLM for one job ad.

    The rules come from ``prompts/analyse.md``; the job ad text is inserted
    where the ``{job_text}`` placeholder appears.
    """
    return _load_prompt("analyse").replace("{job_text}", job_text)


def analyse_job(name: str) -> JobAnalysis:
    """Read ``jobs/<name>.txt``, analyse it via the LLM, and return a JobAnalysis."""
    job_path = JOBS_DIR / f"{name}.txt"
    if not job_path.is_file():
        raise FileNotFoundError(f"Job ad not found: {job_path.resolve()}")

    job_text = job_path.read_text(encoding="utf-8")
    if not job_text.strip():
        raise ValueError(f"Job ad is empty: {job_path}")

    client = get_client()
    result = parse_json_response(
        client=client,
        messages=[{"role": "user", "content": build_prompt(job_text)}],
        schema=JobAnalysis,
    )
    result.source_file = job_path.name
    return result


def save_analysis(result: JobAnalysis, name: str) -> Path:
    """Serialise the analysis to ``output/<name>.analysis.json`` and return its path."""
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    out_path = OUTPUT_DIR / f"{name}.analysis.json"
    out_path.write_text(result.model_dump_json(indent=2), encoding="utf-8")
    return out_path


def main(argv: list[str] | None = None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    if len(argv) != 1:
        print("Usage: python -m cv_tailor.analyse <job_name>")
        print("  Reads jobs/<job_name>.txt and writes output/<job_name>.analysis.json")
        return 1

    name = argv[0]
    try:
        result = analyse_job(name)
    except (FileNotFoundError, ValueError, LLMError) as exc:
        print(f"ERROR: {exc}")
        return 1

    out_path = save_analysis(result, name)
    print(f"Saved analysis to {out_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
