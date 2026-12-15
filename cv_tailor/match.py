"""Match a job ad against the CV to produce a tailoring plan.

The tailoring plan controls ordering and emphasis only. Nothing is deleted:
every skill, role, education entry, and bullet from the source CV is kept.

Usage:
    python -m cv_tailor.match <job_name>

Reads ``jobs/<job_name>.txt`` and writes ``output/<name>.match.json``.
"""

from __future__ import annotations

import json
import logging
import re
import sys
from pathlib import Path
from typing import Any

from cv_tailor.schemas import JobAnalysis, TailoringPlan
from llm import get_client, parse_json_response, LLMError

JOBS_DIR = Path("jobs")
OUTPUT_DIR = Path("output")

logger = logging.getLogger("cv_tailor.match")


def load_cv() -> dict[str, Any]:
    """Load the read-only source-of-truth CV."""
    cv_path = Path("venkata_narendra_cv_source_of_truth.json")
    with open(cv_path, "r", encoding="utf-8") as f:
        return json.load(f)


def extract_requirements(client, job_text: str) -> JobAnalysis:
    """Ask the model to extract requirements from the job ad."""
    prompt = (
        "Extract requirements from this job advertisement. Return a JSON object "
        "with: must_have_skills (explicitly required skills), "
        "nice_to_have_skills (preferred skills), keywords (important terms), "
        "seniority (seniority level implied by title/requirements). "
        "Only use information stated in the job ad; do not invent.\n\n"
        f"Job ad:\n{job_text}"
    )
    return parse_json_response(
        client=client,
        messages=[{"role": "user", "content": prompt}],
        schema=JobAnalysis,
        step="match",
    )


def compute_emphasis(
    job_analysis: JobAnalysis, cv: dict[str, Any]
) -> TailoringPlan:
    """Compute ordering/emphasis from job requirements vs CV content.

    Returns a TailoringPlan with:
    - skill_category_order: category keys sorted by relevance
    - experience_order: role indices sorted by relevance (newest first for ties)
    - keyword_terms: set of keywords to emphasize
    - category_scores: relevance score per skill category
    - role_scores: relevance score per experience role index
    """
    req_terms = set()
    for s in job_analysis.must_have_skills:
        req_terms.update(s.lower().split())
    for s in job_analysis.nice_to_have_skills:
        req_terms.update(s.lower().split())
    for k in job_analysis.keywords:
        req_terms.update(k.lower().split())

    # Score skill categories by overlap with required terms
    tech_skills = cv.get("technical_skills", {})
    category_scores: dict[str, int] = {}
    for cat, items in tech_skills.items():
        score = sum(1 for item in items if item.lower() in req_terms)
        category_scores[cat] = score
    skill_category_order = sorted(
        tech_skills.keys(), key=lambda c: category_scores.get(c, 0), reverse=True
    )

    # Score experience roles by relevance; newest first for ties
    experiences = cv.get("professional_experience", [])
    role_scores: dict[int, int] = {}
    for idx, exp in enumerate(experiences):
        text = " ".join(exp.get("responsibilities_and_achievements", [])).lower()
        text += " " + exp.get("job_title", "").lower()
        text += " " + exp.get("employer", "").lower()
        score = sum(1 for term in req_terms if term in text)
        role_scores[idx] = score
    # Sort by score desc, then by index desc (newest first for equal scores)
    experience_order = sorted(
        range(len(experiences)),
        key=lambda i: (role_scores.get(i, 0), i),
        reverse=True,
    )

    return TailoringPlan(
        skill_category_order=skill_category_order,
        experience_order=experience_order,
        keyword_terms=sorted(req_terms),
        category_scores=category_scores,
        role_scores=role_scores,
    )


def match_job(name: str) -> tuple[JobAnalysis, TailoringPlan]:
    """Analyze job ad and compute tailoring plan."""
    job_path = JOBS_DIR / f"{name}.txt"
    if not job_path.is_file():
        raise FileNotFoundError(f"Job ad not found: {job_path.resolve()}")

    job_text = job_path.read_text(encoding="utf-8")
    if not job_text.strip():
        raise ValueError(f"Job ad is empty: {job_path}")

    client = get_client()
    try:
        job_analysis = extract_requirements(client, job_text)
    except LLMError as exc:
        logger.warning(
            "Match model failed after retries; using empty analysis. Reason: %s",
            exc,
        )
        print(
            "[cv_tailor] Match model failed; using empty requirements. "
            f"Reason: {exc}",
        )
        job_analysis = JobAnalysis(
            must_have_skills=[],
            nice_to_have_skills=[],
            keywords=[],
            seniority="",
            minimum_years=None,
            source_file=job_path.name,
        )
    cv = load_cv()
    plan = compute_emphasis(job_analysis, cv)

    return job_analysis, plan


def save_match(name: str, job_analysis: JobAnalysis, plan: TailoringPlan) -> Path:
    """Save match result to output/<name>.match.json."""
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    out_path = OUTPUT_DIR / f"{name}.match.json"
    data = {
        "job_analysis": job_analysis.model_dump(),
        "plan": plan.model_dump(),
    }
    out_path.write_text(json.dumps(data, indent=2), encoding="utf-8")
    return out_path


def main(argv: list[str] | None = None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    if len(argv) != 1:
        print("Usage: python -m cv_tailor.match <job_name>")
        print("  Reads jobs/<job_name>.txt and writes output/<name>.match.json")
        return 1

    name = argv[0]
    try:
        job_analysis, plan = match_job(name)
    except (FileNotFoundError, ValueError) as exc:
        print(f"ERROR: {exc}")
        return 1

    out_path = save_match(name, job_analysis, plan)
    print(f"Saved match to {out_path}")
    print(f"  seniority: {job_analysis.seniority}")
    print(f"  must-haves: {len(job_analysis.must_have_skills)}")
    print(f"  nice-to-haves: {len(job_analysis.nice_to_have_skills)}")
    print(f"  keywords: {len(job_analysis.keywords)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
