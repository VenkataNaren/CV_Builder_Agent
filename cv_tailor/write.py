"""Write a tailored CV from the full source CV.

Principle: start from the full CV and tailor it. Matching only controls
ordering and emphasis. Nothing is deleted because it didn't match or failed
review.

The model writes the summary and lightly rephrases/reorders bullets
(one call per role). Names, employers, titles, dates, skills and education
are copied verbatim from the CV.

Usage:
    python -m cv_tailor.write <job_name>

Reads ``output/<name>.match.json`` and the CV, writes
``output/<name>.draft.json``.
"""

from __future__ import annotations

import json
import re
import sys
from pathlib import Path
from typing import Any, List

from pydantic import BaseModel, Field

from cv_tailor.profile import (
    DEFAULT_MINIMUM_YEARS,
    DEFAULT_ROLE,
    TailoringProfile,
    compute_cv_supported_years,
    determine_profile_years,
    profile_text_from_profile,
    write_profile,
)
from cv_tailor.render import SKILL_CATEGORY_LABELS
from cv_tailor.schemas import (
    Gap,
    JobAnalysis,
    MatchResult,
    RoleBullet,
    RoleEntry,
    SkillCategory,
    TailoredCV,
    TailoringPlan,
)
from cv_tailor.verify import review_draft
from llm import get_client, parse_json_response

CV_PATH = Path("venkata_narendra_cv_source_of_truth.json")
OUTPUT_DIR = Path("output")


class _RephraseItem(BaseModel):
    original_index: int = Field(description="0-based index of the original bullet.")
    rephrased_text: str = Field(description="Lightly rephrased bullet text.")


class _RephraseResult(BaseModel):
    bullets: List[_RephraseItem] = Field(
        default_factory=list, description="Rephrased bullets."
    )


def load_cv() -> dict[str, Any]:
    """Load the read-only source-of-truth CV."""
    with open(CV_PATH, "r", encoding="utf-8") as f:
        return json.load(f)


def _format_date(ym: str) -> str:
    """Convert YYYY-MM to 'Mon YYYY' or keep 'Present'."""
    if not ym or ym.lower() in ("present", ""):
        return "Present"
    m = re.match(r"(\d{4})-(\d{2})", ym)
    if not m:
        return ym
    year, month = int(m.group(1)), int(m.group(2))
    months = [
        "Jan", "Feb", "Mar", "Apr", "May", "Jun",
        "Jul", "Aug", "Sep", "Oct", "Nov", "Dec",
    ]
    return f"{months[month - 1]} {year}"


def _category_heading(key: str) -> str:
    """Convert a skill category key to a readable heading.

    Uses an explicit label map; falls back to title-casing for unknown keys.
    """
    return SKILL_CATEGORY_LABELS.get(key, " ".join(w.capitalize() for w in key.split("_")))


def _dedupe_preserve_order(items: list[str]) -> list[str]:
    seen: set[str] = set()
    result: list[str] = []
    for item in items:
        key = item.strip().lower()
        if key and key not in seen:
            seen.add(key)
            result.append(item.strip())
    return result


def write_initial_draft(
    match_result: MatchResult,
    cv_data: dict[str, Any],
) -> TailoredCV:
    """Build the initial tailored draft from the full CV.

    - Copies contact, headline, education, AI training verbatim.
    - Model writes the summary (3-4 lines).
    - Model reorders skill categories by relevance.
    - For each role, model reorders and lightly rephrases bullets
      (one LLM call per role).
    Nothing is deleted.
    """
    plan = match_result.plan
    job_analysis = match_result.job_analysis

    pi = cv_data.get("personal_information", {})
    tech_skills = cv_data.get("technical_skills", {})
    experiences = cv_data.get("professional_experience", [])
    training = cv_data.get("training_and_enterprise_development_alignment", {})
    education = cv_data.get("education", [])

    # --- Contact (copied verbatim) ---
    contact = TailoredCV(
        name=pi.get("full_name", ""),
        phone=pi.get("phone", ""),
        email=pi.get("email", ""),
        linkedin=pi.get("linkedin", ""),
        headline="",
        source_file=job_analysis.source_file,
    )

    # --- Professional Profile (model-written for this job ad; professional_profile used as background) ---
    tailoring_profile: TailoringProfile = write_profile(job_analysis, plan, cv_data)

    # Code sets the headline and the years-of-exposure phrase (N). The model
    # supplies focus only; it never writes the role or years number.
    cv_supported_years = compute_cv_supported_years(cv_data)
    years, is_gap = determine_profile_years(
        job_analysis.minimum_years, cv_supported_years
    )
    contact.headline = DEFAULT_ROLE
    contact.profile_text = profile_text_from_profile(tailoring_profile, years)
    contact.profile_evidence = tailoring_profile.evidence

    if is_gap:
        match_result.gaps.append(
            Gap(
                requirement=f"{job_analysis.minimum_years}+ years experience",
                reason=f"CV supports {cv_supported_years:.0f}+ years of experience.",
            )
        )

    # Copy personal skills in original order (top-level key in CV, not inside personal_information)
    contact.personal_skills = list(cv_data.get("personal_skills", []))

    # --- Skills: all categories, reordered by relevance ---
    skill_categories: list[SkillCategory] = []
    for cat_key in plan.skill_category_order:
        items = tech_skills.get(cat_key, [])
        deduped = _dedupe_preserve_order(items)
        skill_categories.append(
            SkillCategory(
                heading=_category_heading(cat_key),
                skills=deduped,
                relevance_score=plan.category_scores.get(cat_key, 0),
            )
        )
    contact.skills = skill_categories

    # --- Experience: all roles, ordered by plan ---
    role_entries: list[RoleEntry] = []
    for idx in plan.experience_order:
        exp = experiences[idx]
        bullets = []
        for bi, bullet_text in enumerate(exp.get("responsibilities_and_achievements", [])):
            source_id = f"professional_experience[{idx}].responsibilities_and_achievements[{bi}]"
            bullets.append(
                RoleBullet(
                    text=bullet_text,
                    source_id=source_id,
                    source_text=bullet_text,
                )
            )
        role_entries.append(
            RoleEntry(
                employer=exp.get("employer", ""),
                location=exp.get("location", ""),
                job_title=exp.get("job_title", ""),
                start_date=exp.get("start_date", ""),
                end_date=exp.get("end_date", ""),
                bullets=bullets,
                relevance_score=plan.role_scores.get(idx, 0),
            )
        )
    contact.experience = role_entries

    # --- AI training ---
    ai_training = training.get("ai_native_engineering_and_agentic_workflows", [])
    contact.ai_training = list(ai_training)

    # --- Education ---
    contact.education = [dict(e) for e in education]

    # --- Model lightly rephrases/reorders bullets per role (one call per role) ---
    import logging
    logger = logging.getLogger("cv_tailor.write")
    client = get_client()
    for role in contact.experience:
        if not role.bullets:
            continue
        bullets_text = "\n".join(f"{i+1}. {b.text}" for i, b in enumerate(role.bullets))
        rephrase_prompt = (
            "You are lightly rephrasing and reordering CV bullets for one job role. "
            "Constraints:\n"
            "1. Keep ALL bullets - do not delete any.\n"
            "2. Do not add any skill, tool, number, employer, or date not in the source.\n"
            "3. Do not overclaim: if the source says 'Developing as an AI-native "
            "engineer', do not write 'proven AI expert'.\n"
            "4. Reorder bullets to put the most relevant ones first for this job.\n"
            "5. Lightly rephrase for clarity, but keep the meaning faithful.\n"
            "6. Return a JSON object with 'bullets' array: each item has "
            "'original_index' (0-based) and 'rephrased_text'.\n\n"
            f"Role: {role.job_title} at {role.employer}\n"
            f"Bullets:\n{bullets_text}"
        )
        try:
            result = parse_json_response(
                client=client,
                messages=[{"role": "user", "content": rephrase_prompt}],
                schema=_RephraseResult,
                step="write",
                bullet_id=f"{role.employer}|{role.job_title}",
            )
            reordered: dict[int, str] = {}
            for item in result.bullets:
                oi = item.original_index
                if 0 <= oi < len(role.bullets):
                    reordered[oi] = item.rephrased_text
            new_bullets: list[RoleBullet] = []
            for i, b in enumerate(role.bullets):
                new_text = reordered.get(i, b.text)
                new_bullets.append(
                    RoleBullet(
                        text=new_text,
                        source_id=b.source_id,
                        source_text=b.source_text,
                    )
                )
            role.bullets = new_bullets
        except Exception as exc:
            # If rephrase fails, keep original bullets but log the failure
            logger.warning(
                "Rephrase failed for role %s at %s: %s. Keeping original bullets.",
                role.job_title, role.employer, exc
            )

    return contact


def save_draft(draft: TailoredCV, name: str) -> Path:
    """Serialise the draft to ``output/<name>.draft.json``."""
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    out_path = OUTPUT_DIR / f"{name}.draft.json"
    out_path.write_text(draft.model_dump_json(indent=2), encoding="utf-8")
    return out_path


def main(argv: list[str] | None = None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    if len(argv) != 1:
        print("Usage: python -m cv_tailor.write <job_name>")
        print("  Reads output/<name>.match.json and writes output/<name>.draft.json")
        return 1

    name = argv[0]
    match_path = OUTPUT_DIR / f"{name}.match.json"
    if not match_path.is_file():
        print(f"ERROR: Match result not found: {match_path.resolve()}")
        return 1

    data = json.loads(match_path.read_text(encoding="utf-8"))
    job_analysis = JobAnalysis(**data["job_analysis"])
    plan = TailoringPlan(**data["plan"])
    match_result = MatchResult(job_analysis=job_analysis, plan=plan)

    cv_data = load_cv()
    draft = write_initial_draft(match_result, cv_data)
    out_path = save_draft(draft, name)

    print(f"Saved draft to {out_path}")
    print(f"  skills categories: {len(draft.skills)}")
    print(f"  experience roles: {len(draft.experience)}")
    print(f"  education entries: {len(draft.education)}")
    print(f"  ai training items: {len(draft.ai_training)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
