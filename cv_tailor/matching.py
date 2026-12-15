"""Match job description keywords against CV evidence for ATS optimization."""

from __future__ import annotations

import re
from typing import Any

from cv_tailor.schemas import (
    ATSMatchResult,
    JobDescriptionKeywords,
    KeywordMatch,
)
from cv_tailor.keywords import normalize_keyword, expand_acronyms


def _cv_searchable_text(cv: dict[str, Any]) -> str:
    """Build a single searchable text block from CV evidence."""
    parts: list[str] = []

    # Professional profile
    pp = cv.get("professional_profile", {})
    for key in ("headline", "experience_summary", "ai_engineering_summary"):
        val = pp.get(key)
        if isinstance(val, str) and val:
            parts.append(val)
    for item in pp.get("working_approach", []):
        parts.append(str(item))

    # Technical skills
    for cat_items in cv.get("technical_skills", {}).values():
        if isinstance(cat_items, list):
            parts.extend(str(i) for i in cat_items)

    # Professional experience
    for exp in cv.get("professional_experience", []):
        parts.append(exp.get("job_title", ""))
        parts.append(exp.get("employer", ""))
        parts.extend(exp.get("responsibilities_and_achievements", []))

    # Training
    training = cv.get("training_and_enterprise_development_alignment", {})
    for items in training.values():
        if isinstance(items, list):
            parts.extend(str(i) for i in items)

    # Education
    for edu in cv.get("education", []):
        for v in (edu.get("qualification"), edu.get("institution"), edu.get("location")):
            if v:
                parts.append(str(v))

    # Personal skills
    parts.extend(str(s) for s in cv.get("personal_skills", []))

    return " ".join(parts).lower()


def _find_keyword_in_text(keyword: str, text: str, acronym_map: dict[str, list[str]]) -> tuple[bool, list[str]]:
    """Check if a keyword (or its variations) appears in the text.

    Returns (matched, evidence_snippets).
    """
    norm = normalize_keyword(keyword)
    variations = acronym_map.get(norm, [norm])

    evidence = []
    for var in variations:
        if not var:
            continue
        # Word boundary search for multi-word terms
        if " " in var:
            pattern = r"\b" + re.escape(var) + r"\b"
        else:
            pattern = r"\b" + re.escape(var) + r"\b"
        matches = list(re.finditer(pattern, text, re.IGNORECASE))
        if matches:
            # Extract context snippets
            for m in matches[:3]:  # Limit to 3 snippets
                start = max(0, m.start() - 50)
                end = min(len(text), m.end() + 50)
                snippet = text[start:end].strip()
                evidence.append(f"...{snippet}...")
            return True, evidence

        # Also try prefix match for multi-word terms (e.g., "REST API" matches "REST APIs")
        if " " in var:
            # Check if the variation appears as a prefix of a word in text
            prefix_pattern = r"\b" + re.escape(var) + r"(?:\w+)?\b"
            matches = list(re.finditer(prefix_pattern, text, re.IGNORECASE))
            if matches:
                for m in matches[:3]:
                    start = max(0, m.start() - 50)
                    end = min(len(text), m.end() + 50)
                    snippet = text[start:end].strip()
                    evidence.append(f"...{snippet}...")
                return True, evidence

    return False, []


def match_keywords(job_keywords: JobDescriptionKeywords, cv: dict[str, Any]) -> ATSMatchResult:
    """Match all job keywords against CV evidence.

    Returns an ATSMatchResult with per-keyword matches, overall score, and missing keywords.
    """
    cv_text = _cv_searchable_text(cv)
    acronym_map = expand_acronyms(job_keywords.all_keywords)

    keyword_matches: list[KeywordMatch] = []
    matched_keywords: list[str] = []
    missing_keywords: list[str] = []

    for kw in job_keywords.all_keywords:
        matched, evidence = _find_keyword_in_text(kw, cv_text, acronym_map)
        match_type = "none"
        if matched:
            # Determine match type
            norm = normalize_keyword(kw)
            if norm in cv_text:
                match_type = "exact"
            elif any(var in cv_text for var in acronym_map.get(norm, []) if var != norm):
                match_type = "acronym"
            else:
                match_type = "partial"
            matched_keywords.append(kw)
        else:
            missing_keywords.append(kw)

        keyword_matches.append(KeywordMatch(
            keyword=kw,
            matched=matched,
            cv_evidence=evidence,
            match_type=match_type,
        ))

    total = len(job_keywords.all_keywords)
    matched_count = len(matched_keywords)
    match_score = (matched_count / total * 100) if total > 0 else 100.0

    return ATSMatchResult(
        job_keywords=job_keywords,
        keyword_matches=keyword_matches,
        matched_keywords=matched_keywords,
        missing_keywords=missing_keywords,
        match_score=round(match_score, 1),
        matched_count=matched_count,
        total_count=total,
    )


def get_missing_keywords_by_category(match_result: ATSMatchResult, job_keywords: JobDescriptionKeywords) -> dict[str, list[str]]:
    """Group missing keywords by category for reporting."""
    missing_set = set(match_result.missing_keywords)
    result = {}
    for cat in ["required_skills", "preferred_skills", "tools_technologies",
                "job_title_keywords", "certifications", "methodologies", "soft_skills"]:
        cat_kw = getattr(job_keywords, cat, [])
        missing_in_cat = [kw for kw in cat_kw if kw in missing_set]
        if missing_in_cat:
            result[cat] = missing_in_cat
    return result