"""Model-written headline and Professional Profile for a specific job ad.

The model writes the headline and profile from the job analysis, the matched
requirements and the CV evidence (``personal_information`` excluded).
``professional_profile`` is used only as background. Every skill, number,
domain and achievement must be supported by the CV.

Usage (from :mod:`cv_tailor.write`):
    profile = write_profile(job_analysis, plan, cv_data)
"""

from __future__ import annotations

import json
import logging
import re
from pathlib import Path
from typing import Any

from pydantic import BaseModel, Field

from cv_tailor.schemas import JobAnalysis, TailoringPlan
from cv_tailor.verify import strip_years_of_experience, verify_profile
from llm import get_client, parse_json_response, LLMError

CV_PATH = Path("venkata_narendra_cv_source_of_truth.json")
OUTPUT_DIR = Path("output")

MAX_ATTEMPTS = 3
DEFAULT_MINIMUM_YEARS = 10
DEFAULT_ROLE = "Senior Software Engineer"

logger = logging.getLogger("cv_tailor.profile")


class TailoringProfile(BaseModel):
    """Headline and Professional Profile written by the model for one job ad."""

    focus: str = Field(
        description=(
            "What the candidate builds, drawn from the job ad and supported "
            "by the CV evidence (e.g. 'enterprise REST APIs and microservices')."
        )
    )
    ai_engineering_summary: str = Field(
        description="1-2 sentences, only as relevant as the ad makes it."
    )
    working_approach: list[str] = Field(
        description="3 short points matching how the ad describes the role.",
        min_length=3,
        max_length=3,
    )
    evidence: dict[str, list[str]] = Field(
        description="JSON paths into the CV that support each field.",
        default_factory=dict,
    )


def load_cv() -> dict[str, Any]:
    """Load the read-only source-of-truth CV."""
    with open(CV_PATH, "r", encoding="utf-8") as f:
        return json.load(f)


def _cv_without_personal_information(cv: dict[str, Any]) -> dict[str, Any]:
    """Return a copy of the CV with ``personal_information`` removed."""
    return {k: v for k, v in cv.items() if k != "personal_information"}


def _evidence_text(cv: dict[str, Any]) -> str:
    """Concatenate CV evidence (no personal_information) into one text block."""
    cv_no_pi = _cv_without_personal_information(cv)

    parts: list[str] = []
    pp = cv_no_pi.get("professional_profile", {})
    parts.append("[professional_profile - background only]")
    for key in ("headline", "experience_summary", "ai_engineering_summary"):
        val = pp.get(key)
        if isinstance(val, str) and val:
            parts.append(f"{key}: {val}")
    approach = pp.get("working_approach")
    if isinstance(approach, list):
        parts.append("working_approach: " + "; ".join(approach))

    parts.append("[technical_skills]")
    for cat, items in cv_no_pi.get("technical_skills", {}).items():
        if isinstance(items, list):
            parts.append(f"{cat}: {', '.join(items)}")

    parts.append("[professional_experience]")
    for exp in cv_no_pi.get("professional_experience", []):
        bits = [
            exp.get("job_title", ""),
            exp.get("employer", ""),
            exp.get("location", ""),
            exp.get("start_date", ""),
            exp.get("end_date", ""),
        ]
        bits += exp.get("responsibilities_and_achievements", [])
        parts.append(" ".join(str(b) for b in bits if b))

    parts.append("[training]")
    training = cv_no_pi.get("training_and_enterprise_development_alignment", {})
    for key, items in training.items():
        if isinstance(items, list):
            parts.append(f"{key}: " + "; ".join(items))

    parts.append("[education]")
    for edu in cv_no_pi.get("education", []):
        parts.append(
            " ".join(
                str(v)
                for v in (edu.get("qualification"), edu.get("institution"), edu.get("location"))
                if v
            )
        )

    parts.append("[personal_skills]")
    for skill in cv_no_pi.get("personal_skills", []):
        parts.append(str(skill))

    return "\n".join(parts)


def _parse_ym(ym: str) -> tuple[int, int]:
    """Parse 'YYYY-MM' into (year, month)."""
    m = re.match(r"(\d{4})-(\d{2})", ym or "")
    if not m:
        raise ValueError(f"Invalid date: {ym}")
    return int(m.group(1)), int(m.group(2))


def compute_cv_supported_years(cv_data: dict[str, Any]) -> float:
    """Compute total years of software engineering experience supported by the CV.

    Sums the duration of each professional_experience role from start_date to
    end_date (or today if 'Present').
    """
    from datetime import date

    total_months = 0
    today = date.today()
    for exp in cv_data.get("professional_experience", []):
        start = exp.get("start_date", "")
        end = exp.get("end_date", "")
        if not start:
            continue
        try:
            sy, sm = _parse_ym(start)
        except ValueError:
            continue
        if end and end.lower() != "present":
            try:
                ey, em = _parse_ym(end)
            except ValueError:
                continue
        else:
            ey, em = today.year, today.month
        months = (ey - sy) * 12 + (em - sm)
        if months > 0:
            total_months += months
    return total_months / 12


def determine_profile_years(
    minimum_years: int | None, cv_supported_years: float
) -> tuple[int, bool]:
    """Determine the years number to write and whether it's a gap.

    Returns ``(years, is_gap)``:
    - If ``minimum_years`` is None: use ``DEFAULT_MINIMUM_YEARS``, no gap.
    - If ``minimum_years`` <= CV supported years: use ``minimum_years``, no gap.
    - If ``minimum_years`` > CV supported years: use ``DEFAULT_MINIMUM_YEARS``, gap=True.
    """
    if minimum_years is None:
        return DEFAULT_MINIMUM_YEARS, False
    if minimum_years <= cv_supported_years:
        return minimum_years, False
    return DEFAULT_MINIMUM_YEARS, True


def insert_years_phrase(profile_text: str, years: int) -> str:
    """Prepend ``years+ years of software engineering experience.`` to profile text."""
    years_sentence = f"{years}+ years of software engineering experience."
    if profile_text:
        return years_sentence + " " + profile_text
    return years_sentence


def strip_years_clean(text: str) -> str:
    """Remove years-of-experience phrases and any leading stray punctuation.

    Stripping a leading "17+ years’ experience" must not leave a stray
    apostrophe (e.g. "’ experience building..."). Returns text that starts
    with a word, or "" if nothing usable remains.
    """
    cleaned = strip_years_of_experience(text or "")
    cleaned = re.sub(r"^[\s’'\",;:]+", "", cleaned)
    cleaned = cleaned.strip()
    return cleaned


def build_opening_sentence(focus: str, years: int) -> str:
    """Build the single opening sentence of the Professional Profile.

    Code supplies the role (``DEFAULT_ROLE``) and years ``N`` (from the years
    rule); the model supplies ``focus``.
    """
    return (
        f"{DEFAULT_ROLE} with {years}+ years of software engineering experience "
        f"building {focus}."
    )


def assemble_profile_text(
    opening: str, ai_summary: str, working_approach: list[str]
) -> str:
    """Combine the opening sentence, AI summary and working approach into one paragraph."""
    approach_parts: list[str] = []
    for i, item in enumerate(working_approach):
        item = (item or "").rstrip(".")
        if not item:
            continue
        if i == 0:
            approach_parts.append(item)
        else:
            approach_parts.append(item[0].lower() + item[1:] if item else item)
    approach_sentence = ", ".join(approach_parts)
    if approach_sentence and not approach_sentence.endswith("."):
        approach_sentence += "."

    parts = [p for p in [opening, ai_summary, approach_sentence] if p]
    return " ".join(parts)


def _build_prompt(
    job_analysis: JobAnalysis,
    plan: TailoringPlan,
    cv_evidence: str,
) -> str:
    """Build the instruction prompt sent to the LLM."""
    return f"""You are writing a tailored headline and Professional Profile for a CV, specific to one job advertisement.

You are given:
- the job analysis (requirements extracted from the ad)
- the matched requirements (which CV skills/roles match, with scores)
- CV evidence (skills, experience, training, education, personal_skills, and professional_profile as background only)

personal_information is deliberately excluded - do not invent or use names, phones, emails, or LinkedIn.

Constraints:
- Every skill, number, domain, technology and achievement must be supported by the CV evidence. Do not claim anything not in the CV.
- Do not claim gap requirements (requirements the CV does not meet).
- For AI-native skills the CV only describes as "Developing as...", keep "developing" wording - do not claim proven expertise.
- Never state a total number of years of experience anywhere - code inserts the years phrase from the job ad's stated minimum and what the CV supports. Technology versions like "Java 17+" are fine - they are not experience claims.
- focus: what the candidate builds, drawn from the job ad and supported by the CV (e.g. "enterprise REST APIs, event-driven microservices and distributed systems"). Code will combine the role "Senior Software Engineer", focus and years into the profile opening sentence.
- Mention testing and CI/CD only once across the whole profile.
- Keep the profile to 3-4 sentences total (the opening sentence counts as one).
- ai_engineering_summary: 1-2 sentences, only as relevant as the ad makes it (omit or keep brief if the ad does not ask for AI).
- working_approach: exactly 3 short points matching how the ad describes the role.
- evidence: JSON paths into the CV that support each field (keys: focus, ai_engineering_summary, working_approach).

Example reply:
{{
  "focus": "enterprise REST APIs, event-driven microservices and distributed systems",
  "ai_engineering_summary": "Developing as an AI-native engineer, building multi-agent systems.",
  "working_approach": [
    "Takes ownership of technical outcomes.",
    "Applies automated testing, CI/CD and code-quality practices.",
    "Mentors engineers and shares knowledge across teams."
  ],
  "evidence": {{
    "focus": ["professional_experience[0].responsibilities_and_achievements[0]"],
    "ai_engineering_summary": ["training_and_enterprise_development_alignment.ai_native_engineering_and_agentic_workflows"],
    "working_approach": ["professional_profile.working_approach"]
  }}
}}

Return a single valid JSON object only. No markdown code fences, no extra text.

JOB ANALYSIS:
must_have_skills: {job_analysis.must_have_skills}
nice_to_have_skills: {job_analysis.nice_to_have_skills}
keywords: {job_analysis.keywords}
seniority: {job_analysis.seniority}
minimum_years: {job_analysis.minimum_years}

MATCHED REQUIREMENTS (CV skills/roles that match, higher score = more relevant):
skill_category_order: {plan.skill_category_order}
category_scores: {plan.category_scores}
experience_order: {plan.experience_order}
role_scores: {plan.role_scores}
keyword_terms: {plan.keyword_terms}

CV EVIDENCE (personal_information excluded):
{cv_evidence}
"""


def write_profile(
    job_analysis: JobAnalysis,
    plan: TailoringPlan,
    cv_data: dict[str, Any],
    client=None,
) -> TailoringProfile:
    """Ask the model to write the focus and profile parts for one job ad.

    The model supplies ``focus``, ``ai_engineering_summary`` and
    ``working_approach``. Code (in the caller) supplies the role
    (``DEFAULT_ROLE``) and years number and assembles the opening sentence.

    Retries up to ``MAX_ATTEMPTS`` times with the failure reasons. On total
    failure, falls back to a clean profile built from the CV background and
    logs that fact to the console.
    """
    if client is None:
        client = get_client()

    cv_evidence = _evidence_text(cv_data)
    profile = cv_data.get("professional_profile", {})
    last_reasons: list[str] = []

    for attempt in range(1, MAX_ATTEMPTS + 1):
        prompt = _build_prompt(job_analysis, plan, cv_evidence)
        if last_reasons:
            prompt += (
                "\n\nPrevious attempts failed for these reasons. Fix them:\n"
                + "\n".join(f"- {r}" for r in last_reasons)
            )

        try:
            result = parse_json_response(
                client=client,
                messages=[{"role": "user", "content": prompt}],
                schema=TailoringProfile,
                step="profile",
            )
        except LLMError as exc:
            last_reasons.append(f"attempt {attempt}: model call failed - {exc}")
            logger.warning("Profile model call failed: %s", exc)
            continue

        # Fact-check the model-supplied fields against the CV evidence.
        ok, reasons = verify_profile(result, cv_data)
        if ok:
            # Reject a profile with no role - it cannot build the opening sentence.
            role_issues = validate_profile(result)
            if role_issues:
                reasons.extend(role_issues)
            else:
                logger.info("Profile written by the model on attempt %d", attempt)
                print("[cv_tailor] Profile written by the model for this job ad.")
                return result

        last_reasons.append(
            f"attempt {attempt}: unsupported claims - " + "; ".join(reasons)
        )
        logger.warning("Profile fact-check failed: %s", reasons)

    # --- Fallback: clean profile built from CV background (no cut-up text) ---
    logger.warning(
        "Profile model failed after %d attempts; using fallback profile.",
        MAX_ATTEMPTS,
    )
    print(
        "[cv_tailor] Profile model failed after "
        f"{MAX_ATTEMPTS} attempts; using fallback profile. "
        f"Reasons: {'; '.join(last_reasons)}",
    )

    focus = _clean_focus(profile.get("experience_summary", ""))
    ai_engineering_summary = strip_years_clean(
        profile.get("ai_engineering_summary", "")
    )
    working_approach = [
        strip_years_clean(str(a)) for a in profile.get("working_approach", [])
    ]
    working_approach = [a for a in working_approach if a]
    while len(working_approach) < 3:
        working_approach.append("")
    working_approach = working_approach[:3]

    return TailoringProfile(
        focus=focus,
        ai_engineering_summary=ai_engineering_summary,
        working_approach=working_approach,
        evidence={},
    )


def _clean_focus(text: str) -> str:
    """Derive a clean focus phrase from a CV background field.

    Strips years phrases and leading "experience/building" words so the focus
    is a clean object (e.g. "enterprise REST APIs"), never cut-up mid-sentence
    text with a stray apostrophe.
    """
    cleaned = strip_years_clean(text or "")
    # Drop leading "experience" / "building" words left after year stripping.
    for word in ("experience", "building", "builds", "build"):
        cleaned = re.sub(
            r"^" + re.escape(word) + r"\b\s*", "", cleaned, flags=re.IGNORECASE
        )
    cleaned = cleaned.strip(" ,;:.")
    if not cleaned or not cleaned[0].isalpha():
        cleaned = "modern software systems"
    return cleaned


def profile_text_from_profile(profile: TailoringProfile, years: int) -> str:
    """Combine profile fields into one Professional Profile paragraph.

    Builds the single opening sentence from the code-supplied role and years
    number and the model-supplied focus, then appends the AI summary and
    working approach.
    """
    opening = build_opening_sentence(profile.focus, years)
    return assemble_profile_text(
        opening, profile.ai_engineering_summary, profile.working_approach
    )


def validate_profile(profile: TailoringProfile) -> list[str]:
    """Return validation issues for a TailoringProfile.

    A profile is rejected when the model supplies no focus (it cannot build
    the opening sentence).
    """
    issues: list[str] = []
    if not profile.focus or not profile.focus.strip():
        issues.append("focus is empty")
    return issues


def validate_profile_text(profile_text: str) -> list[str]:
    """Return validation issues for an assembled profile text.

    Rejects a stray apostrophe before "experience" (cut-up text from naively
    stripping a years phrase) and a repeated "experience" sentence.
    """
    issues: list[str] = []
    if "’ experience" in profile_text or "' experience" in profile_text:
        issues.append("stray apostrophe before 'experience'")
    if profile_text.count("experience") > 1:
        issues.append("'experience' mentioned more than once")
    return issues


def _cap_sentences(text: str, max_sentences: int = 4) -> str:
    """Cap ``text`` to at most ``max_sentences`` sentences."""
    text = text.strip()
    if not text:
        return text
    parts = re.split(r"(?<=[.!?])\s+", text)
    if len(parts) <= max_sentences:
        return text
    return " ".join(parts[:max_sentences]).rstrip() + "."


def _dedupe_testing_cicd(text: str) -> str:
    """Best-effort: keep testing and CI/CD mentioned only once.

    Removes a repeated testing/CI/CD clause when it appears more than once.
    """
    lowered = text.lower()
    testing_terms = ["automated testing", "testing", "ci/cd", "ci/cd and code-quality"]
    # If "testing" appears more than once, keep the first occurrence only.
    for term in ("testing", "ci/cd"):
        matches = [m for m in re.finditer(re.escape(term), lowered)]
        if len(matches) > 1:
            # Remove subsequent sentences that (re)introduce the term.
            sentences = re.split(r"(?<=[.!?])\s+", text)
            kept = []
            seen_term = False
            for sentence in sentences:
                s_low = sentence.lower()
                has_term = term in s_low
                if has_term and seen_term:
                    continue  # drop duplicate mention
                if has_term:
                    seen_term = True
                kept.append(sentence)
            text = " ".join(kept).strip()
            if text and not text.endswith("."):
                text += "."
    return text
