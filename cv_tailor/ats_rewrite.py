"""ATS-optimized rewriting of CV content using job description keywords.

Rewrites Summary, Skills, and Experience bullets to naturally include
relevant keywords from the job description using exact wording.
"""

from __future__ import annotations

import json
import logging
import re
from pathlib import Path
from typing import Any, List

from pydantic import BaseModel, Field

from cv_tailor.schemas import (
    ATSMatchResult,
    ATSBullet,
    JobAnalysis,
    JobDescriptionKeywords,
    MatchResult,
    RoleBullet,
    RoleEntry,
    SkillCategory,
    TailoredCV,
    TailoringPlan,
)
from cv_tailor.keywords import normalize_keyword
from llm import get_client, parse_json_response, LLMError

PROMPTS_DIR = Path("prompts")
logger = logging.getLogger("cv_tailor.ats_rewrite")


class _RewriteSummaryResult(BaseModel):
    summary: str
    keywords_used: List[str]


class _RewriteSkillsResult(BaseModel):
    categories: List[dict]  # Each: {heading, skills, keywords_used}


class _RewriteBulletsResult(BaseModel):
    bullets: List[dict]  # Each: {original_index, optimized_text, action_verb, tools_tech, has_metric, keywords_included}


def _load_prompt(name: str) -> str:
    return (PROMPTS_DIR / f"{name}.md").read_text(encoding="utf-8")


def rewrite_summary_for_ats(
    job_analysis: JobAnalysis,
    match_result: ATSMatchResult,
    cv_data: dict[str, Any],
    existing_summary: str,
) -> tuple[str, list[str]]:
    """Rewrite the professional summary to include matched keywords naturally."""
    client = get_client()

    # Build context with matched keywords and CV evidence
    matched_kw = match_result.matched_keywords
    missing_kw = match_result.missing_keywords[:10]  # Top 10 missing for awareness

    cv_evidence = cv_data.get("professional_profile", {})
    experience_summary = cv_evidence.get("experience_summary", "")
    ai_summary = cv_evidence.get("ai_engineering_summary", "")
    working_approach = cv_evidence.get("working_approach", [])

    prompt = _load_prompt("rewrite_summary").replace("{job_text}", json.dumps({
        "job_title": job_analysis.keywords[0] if job_analysis.keywords else "the role",
        "matched_keywords": matched_kw[:20],
        "missing_keywords": missing_kw,
        "cv_experience_summary": experience_summary,
        "cv_ai_summary": ai_summary,
        "cv_working_approach": working_approach,
        "existing_summary": existing_summary,
    }, indent=2))

    try:
        result = parse_json_response(
            client=client,
            messages=[{"role": "user", "content": prompt}],
            schema=_RewriteSummaryResult,
            step="rewrite_summary",
        )
        return result.summary, result.keywords_used
    except LLMError as exc:
        logger.warning("Summary rewrite failed: %s. Using existing.", exc)
        return existing_summary, []


def rewrite_skills_for_ats(
    job_analysis: JobAnalysis,
    match_result: ATSMatchResult,
    cv_data: dict[str, Any],
    existing_skills: List[SkillCategory],
) -> List[SkillCategory]:
    """Reorder and annotate skill categories with matched keywords."""
    client = get_client()

    matched_kw = set(match_result.matched_keywords)

    # Build skills context
    skills_context = []
    for cat in existing_skills:
        cat_matched = [kw for kw in cat.skills if normalize_keyword(kw) in {normalize_keyword(m) for m in matched_kw}]
        skills_context.append({
            "heading": cat.heading,
            "skills": cat.skills,
            "matched_keywords": cat_matched,
        })

    prompt = _load_prompt("rewrite_skills").replace("{job_text}", json.dumps({
        "matched_keywords": list(matched_kw)[:30],
        "skills_categories": skills_context,
    }, indent=2))

    try:
        result = parse_json_response(
            client=client,
            messages=[{"role": "user", "content": prompt}],
            schema=_RewriteSkillsResult,
            step="rewrite_skills",
        )
        # Rebuild SkillCategory objects
        new_categories = []
        for cat_data in result.categories:
            new_categories.append(SkillCategory(
                heading=cat_data["heading"],
                skills=cat_data["skills"],
                relevance_score=len(cat_data.get("keywords_used", [])),
            ))
        return new_categories
    except LLMError as exc:
        logger.warning("Skills rewrite failed: %s. Using existing.", exc)
        return existing_skills


def rewrite_bullets_for_ats(
    job_analysis: JobAnalysis,
    match_result: ATSMatchResult,
    role: RoleEntry,
    cv_data: dict[str, Any],
) -> tuple[List[RoleBullet], List[ATSBullet]]:
    """Rewrite experience bullets for ATS optimization.

    Returns (updated RoleBullets, ATSBullet metadata).
    """
    client = get_client()

    matched_kw = set(match_result.matched_keywords)
    missing_kw = set(match_result.missing_keywords)

    # Build bullet context
    bullets_text = "\n".join(f"{i+1}. {b.text}" for i, b in enumerate(role.bullets))

    # Find relevant keywords for this role
    role_text = " ".join([
        role.job_title, role.employer,
        * [b.text for b in role.bullets]
    ]).lower()
    relevant_kw = [kw for kw in matched_kw if any(w in role_text for w in kw.lower().split())]
    relevant_missing = [kw for kw in missing_kw if any(w in role_text for w in kw.lower().split())][:5]

    prompt = _load_prompt("rewrite_bullets").replace("{job_text}", json.dumps({
        "role_title": role.job_title,
        "employer": role.employer,
        "matched_keywords": relevant_kw[:15],
        "missing_keywords": relevant_missing,
        "bullets": [{"index": i, "text": b.text} for i, b in enumerate(role.bullets)],
    }, indent=2))

    try:
        result = parse_json_response(
            client=client,
            messages=[{"role": "user", "content": prompt}],
            schema=_RewriteBulletsResult,
            step="rewrite_bullets",
            bullet_id=f"{role.employer}|{role.job_title}",
        )

        # Build updated bullets and metadata
        new_bullets = []
        ats_bullets = []
        for item in result.bullets:
            oi = item["original_index"]
            if 0 <= oi < len(role.bullets):
                orig = role.bullets[oi]
                new_bullets.append(RoleBullet(
                    text=item["optimized_text"],
                    source_id=orig.source_id,
                    source_text=orig.source_text,
                ))
                ats_bullets.append(ATSBullet(
                    original_text=orig.text,
                    optimized_text=item["optimized_text"],
                    action_verb=item.get("action_verb", ""),
                    tools_tech=item.get("tools_tech", []),
                    has_metric=item.get("has_metric", False),
                    keywords_included=item.get("keywords_included", []),
                ))
            else:
                # Fallback to original
                orig = role.bullets[oi] if oi < len(role.bullets) else role.bullets[0]
                new_bullets.append(orig)
                ats_bullets.append(ATSBullet(
                    original_text=orig.text,
                    optimized_text=orig.text,
                    action_verb="",
                    tools_tech=[],
                    has_metric=False,
                    keywords_included=[],
                ))
        return new_bullets, ats_bullets
    except LLMError as exc:
        logger.warning("Bullets rewrite failed for %s: %s. Using originals.", role.job_title, exc)
        ats_bullets = [ATSBullet(
            original_text=b.text,
            optimized_text=b.text,
            action_verb="",
            tools_tech=[],
            has_metric=False,
            keywords_included=[],
        ) for b in role.bullets]
        return role.bullets, ats_bullets


def apply_ats_optimization(
    draft: TailoredCV,
    job_analysis: JobAnalysis,
    match_result: ATSMatchResult,
    cv_data: dict[str, Any],
) -> tuple[TailoredCV, List[ATSBullet]]:
    """Apply ATS optimization to the entire draft.

    Returns (optimized draft, all ATSBullet metadata).
    """
    all_ats_bullets: List[ATSBullet] = []

    # 1. Rewrite summary
    if draft.profile_text:
        new_summary, kw_used = rewrite_summary_for_ats(
            job_analysis, match_result, cv_data, draft.profile_text
        )
        draft.profile_text = new_summary

    # 2. Rewrite skills
    if draft.skills:
        draft.skills = rewrite_skills_for_ats(
            job_analysis, match_result, cv_data, draft.skills
        )

    # 3. Rewrite bullets for each role
    for role in draft.experience:
        new_bullets, ats_bullets = rewrite_bullets_for_ats(
            job_analysis, match_result, role, cv_data
        )
        role.bullets = new_bullets
        all_ats_bullets.extend(ats_bullets)

    return draft, all_ats_bullets