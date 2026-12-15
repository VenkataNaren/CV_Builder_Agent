"""Review rephrased CV bullets against the source evidence.

Checks that no skill, tool, number, employer, or date was introduced that
is not in the source, and that no overclaiming occurred (e.g. 'Developing as
AI-native' must not become 'proven AI expert').

Returns issues and source IDs that should revert to original CV wording.
"""

from __future__ import annotations

import re
from typing import Any

from pydantic import BaseModel, Field

from cv_tailor.schemas import RoleBullet, TailoredCV, ReviewIssue
from llm import get_client, parse_json_response


def _navigate(cv: dict[str, Any], source_id: str) -> Any:
    node: Any = cv
    for token in re.split(r"\.|\[|\]", source_id):
        token = token.strip()
        if not token:
            continue
        if isinstance(node, dict):
            node = node.get(token)
        elif isinstance(node, list):
            try:
                node = node[int(token)]
            except (IndexError, ValueError):
                return None
        else:
            return None
        if node is None:
            return None
    return node


def _entities_in_text(text: str) -> dict[str, set[str]]:
    numbers = set(re.findall(r"\b\d+(?:\.\d+)?(?:\s*%|[+\-]?)?\b", text))
    multi_proper = set(
        re.findall(r"\b[A-Z][a-zA-Z]+(?:\s+[A-Z][a-zA-Z]+)+\b", text)
    )
    single_proper = set(re.findall(r"\b[A-Z][a-zA-Z]+\b", text))
    dates = set(
        re.findall(
            r"\b\d{4}\b|\b\d{1,2}/\d{4}\b|\b\d{1,2}\s+(?:Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)[a-z]*\s+\d{4}\b",
            text,
        )
    )
    return {
        "numbers": numbers,
        "multi_proper": multi_proper,
        "single_proper": single_proper,
        "dates": dates,
    }


_STOP_SINGLE = {
    "Java", "Spring", "Boot", "Python", "Sql", "Rest", "Api",
    "Etl", "Ci", "Cd", "Aws", "Azure", "Kafka", "Mq", "Jenkins",
    "Docker", "Kubernetes", "Openshift", "Maven", "Ant", "Junit",
    "Mockito", "Oracle", "Db2", "Sybase", "Mongodb", "Couchbase",
    "Rabbitmq", "Activemq", "Salesforce", "Struts", "Hibernate",
    "Eclipse", "Netbeans", "Weblogic", "Websphere", "Jboss", "Tomcat",
    "Jetty", "React", "Jquery", "Bootstrap", "Html", "Css",
    "Javascript", "Jsp", "Servlets", "Swagger", "Openapi",
    "Microsoft", "Entra", "Sap", "Ibm", "Accenture", "Prudential",
    "Great", "Eastern", "Rhb", "Mimos", "Takaful", "Acs", "Xerox",
    "Dagang", "Net", "Technologies",
    "Built", "Developed", "Led", "Designed", "Created", "Implemented",
    "Managed", "Engineered", "Architected", "Deployed",
    "Optimized", "Enhanced", "Maintained", "Supported", "Delivered",
    "The", "And", "Or", "With", "Using", "Via", "For", "At", "In",
    "Ai", "Ml", "Nlp",
}


def check_no_new_entities(rephrased: str, evidence: str) -> tuple[bool, str]:
    re_ent = _entities_in_text(rephrased)
    ev_ent = _entities_in_text(evidence)

    new_numbers = re_ent["numbers"] - ev_ent["numbers"]
    new_dates = re_ent["dates"] - ev_ent["dates"]
    new_multi = re_ent["multi_proper"] - ev_ent["multi_proper"]
    new_single = re_ent["single_proper"] - ev_ent["single_proper"] - _STOP_SINGLE

    if new_numbers:
        return False, f"New numbers introduced: {sorted(new_numbers)}"
    if new_dates:
        return False, f"New dates introduced: {sorted(new_dates)}"
    if new_multi:
        return False, f"New multi-word entities introduced: {sorted(new_multi)}"
    if new_single:
        return False, f"New proper nouns introduced: {sorted(new_single)}"
    return True, ""


def check_overclaim(rephrased: str, evidence: str) -> tuple[bool, str]:
    """Detect overclaiming: source says 'Developing as AI-native' but
    rephrased says 'proven AI expert' or similar."""
    overclaim_patterns = [
        (r"\bproven\s+expert\b", "proven expert"),
        (r"\bexpert\s+in\b", "expert in"),
        (r"\bspecialist\s+in\b", "specialist in"),
        (r"\bproficient\s+in\b", "proficient in"),
        (r"\badvanced\s+\w+\s+skills\b", "advanced skills"),
        (r"\bextensive\s+experience\s+in\b", "extensive experience in"),
    ]
    evidence_lower = evidence.lower()
    for pattern, label in overclaim_patterns:
        if re.search(pattern, rephrased, re.IGNORECASE):
            source_has_developing = "developing" in evidence_lower
            source_has_learning = any(
                w in evidence_lower for w in ["learning", "training", "enablement"]
            )
            if source_has_developing or source_has_learning:
                return (
                    False,
                    f"Overclaim: '{label}' not supported by source evidence "
                    f"(source says 'Developing as...').",
                )
    return True, ""


def review_bullets(
    cv: dict[str, Any],
    role_bullets: list[RoleBullet],
) -> tuple[list[ReviewIssue], list[str]]:
    """Review rephrased bullets against source evidence.

    Returns (issues, source_ids_to_revert).
    """
    issues: list[ReviewIssue] = []
    revert_ids: list[str] = []

    for bullet in role_bullets:
        evidence = _navigate(cv, bullet.source_id)
        evidence_text = evidence if isinstance(evidence, str) else ""

        ok, reason = check_no_new_entities(bullet.text, evidence_text)
        if not ok:
            issues.append(
                ReviewIssue(
                    source_id=bullet.source_id,
                    issue_type="unsupported_claim",
                    description=reason,
                    severity="high",
                )
            )
            revert_ids.append(bullet.source_id)
            continue

        ok2, reason2 = check_overclaim(bullet.text, evidence_text)
        if not ok2:
            issues.append(
                ReviewIssue(
                    source_id=bullet.source_id,
                    issue_type="exaggeration",
                    description=reason2,
                    severity="high",
                )
            )
            revert_ids.append(bullet.source_id)

    return issues, revert_ids


class _ModelIssue(BaseModel):
    source_id: str = Field(default="")
    issue_type: str = Field(default="unsupported_claim")
    description: str = Field(default="")
    severity: str = Field(default="low")


class _ModelResponse(BaseModel):
    issues: List[_ModelIssue] = Field(default_factory=list)


class _BatchedModelIssue(BaseModel):
    source_id: str = Field(default="")
    issue_type: str = Field(default="unsupported_claim")
    description: str = Field(default="")
    severity: str = Field(default="low")


class _BatchedModelResponse(BaseModel):
    issues: List[_BatchedModelIssue] = Field(default_factory=list)


def review_with_model(
    cv: dict[str, Any],
    role_bullets: list[RoleBullet],
) -> list[ReviewIssue]:
    """Use the model to spot exaggeration and weak wording in rephrased bullets.

    Sends all bullets for a role in a single model call (one call per role)
    instead of one call per bullet.
    """
    issues: list[ReviewIssue] = []
    client = get_client()

    non_empty = [b for b in role_bullets if b.text.strip()]
    if not non_empty:
        return issues

    bullet_entries = []
    for bullet in non_empty:
        evidence = _navigate(cv, bullet.source_id)
        evidence_text = evidence if isinstance(evidence, str) else ""
        bullet_entries.append(
            f"Source ID: {bullet.source_id}\n"
            f"Rephrased text: {bullet.text}\n"
            f"Source evidence: {evidence_text}\n"
        )
    bullets_text = "\n---\n".join(bullet_entries)

    prompt = (
        "You are reviewing rephrased CV bullets against their source evidence. "
        "Flag ONLY genuine exaggeration (claims stronger than the source) or "
        "weak wording (hedging, vague, unsubstantiated). Do NOT flag normal "
        "paraphrasing.\n\n"
        "For each bullet below, return any issues in the 'issues' array. "
        "Each issue has: source_id, issue_type "
        "(exaggeration|weak_wording|unsupported_claim), description, "
        "severity (high|low). If no issues for a bullet, omit it. "
        "If no issues at all, return an empty array.\n\n"
        f"Bullets:\n{bullets_text}"
    )

    try:
        result = parse_json_response(
            client=client,
            messages=[{"role": "user", "content": prompt}],
            schema=_BatchedModelResponse,
            step="review",
        )
    except Exception:
        return issues

    for issue in result.issues:
        issues.append(
            ReviewIssue(
                source_id=issue.source_id,
                issue_type=issue.issue_type,
                description=issue.description,
                severity=issue.severity,
            )
        )

    return issues


def apply_review(
    cv: dict[str, Any],
    draft_role_bullets: list[RoleBullet],
) -> tuple[list[RoleBullet], list[ReviewIssue], list[str]]:
    """Apply code-based review to draft bullets.

    Returns (revised_bullets, all_issues, source_ids_to_revert, model_reviewed).
    Reverts bullets with high-severity issues to source_text. ``model_reviewed``
    is False when model-based review could not run for this role.
    """
    code_issues, code_revert = review_bullets(cv, draft_role_bullets)

    model_reviewed = True
    try:
        model_issues = review_with_model(cv, draft_role_bullets)
    except Exception:
        model_issues = []
        model_reviewed = False

    all_issues = code_issues + model_issues
    revert_ids = set(code_revert)

    for issue in model_issues:
        if issue.severity == "high":
            revert_ids.add(issue.source_id)

    revised: list[RoleBullet] = []
    for b in draft_role_bullets:
        if b.source_id in revert_ids:
            revised.append(
                RoleBullet(
                    text=b.source_text,
                    source_id=b.source_id,
                    source_text=b.source_text,
                )
            )
        else:
            revised.append(b)

    return revised, all_issues, list(revert_ids), model_reviewed


def review_draft(cv: dict[str, Any], draft: TailoredCV) -> tuple[TailoredCV, bool]:
    """Review all roles' bullets in the draft. Revert any that fail review.

    Returns ``(draft, model_reviewed)`` where ``model_reviewed`` is True only
    when model-based review completed for every role.
    """
    model_reviewed = True
    for role in draft.experience:
        revised, _issues, _revert_ids, role_reviewed = apply_review(cv, role.bullets)
        role.bullets = revised
        model_reviewed = model_reviewed and role_reviewed
    return draft, model_reviewed


def _cv_evidence_text(cv: dict[str, Any]) -> str:
    """Concatenate all CV evidence (no personal_information) into one text block."""
    parts: list[str] = []
    pp = cv.get("professional_profile", {})
    for key in ("headline", "experience_summary", "ai_engineering_summary"):
        val = pp.get(key)
        if isinstance(val, str) and val:
            parts.append(val)
    for item in pp.get("working_approach", []):
        parts.append(str(item))
    for cat_items in cv.get("technical_skills", {}).values():
        if isinstance(cat_items, list):
            parts.extend(str(i) for i in cat_items)
    for exp in cv.get("professional_experience", []):
        parts.extend(exp.get("responsibilities_and_achievements", []))
    training = cv.get("training_and_enterprise_development_alignment", {})
    for items in training.values():
        if isinstance(items, list):
            parts.extend(str(i) for i in items)
    for edu in cv.get("education", []):
        for v in (edu.get("qualification"), edu.get("institution"), edu.get("location")):
            if v:
                parts.append(str(v))
    parts.extend(str(s) for s in cv.get("personal_skills", []))
    return " ".join(parts)


_YEARS_OF_EXPERIENCE_RE = re.compile(
    r"\b(?:over\s+)?\d+\+?\s+(?:years|yrs?)\b"
    r"|\b\d+\s+years?\s+of\s+experience\b",
    re.IGNORECASE,
)


def has_years_of_experience(text: str) -> bool:
    """Return True if ``text`` states a total number of years of experience.

    Allows version-style references like "Java 17+" (a number not followed by
    "years"/"yrs"), which is a technology version, not an experience claim.
    """
    return bool(_YEARS_OF_EXPERIENCE_RE.search(text or ""))


def strip_years_of_experience(text: str) -> str:
    """Remove total-years-of-experience phrases from ``text``."""
    return _YEARS_OF_EXPERIENCE_RE.sub("", text or "").strip()


def check_no_years_of_experience(text: str) -> tuple[bool, str]:
    """Return (ok, reason). ``ok`` is False when ``text`` states a total
    number of years of experience. Version references like "Java 17+" pass."""
    if has_years_of_experience(text):
        return False, "mentions total years of experience"
    return True, ""


def verify_profile(
    profile: Any,
    cv: dict[str, Any],
) -> tuple[bool, list[str]]:
    """Fact-check a TailoringProfile's fields against the CV evidence.

    Returns (ok, reasons). ``ok`` is False when any profile field introduces
    entities (numbers, dates, proper nouns) not present anywhere in the CV
    evidence (personal_information excluded).

    Years-of-experience claims are no longer rejected here: code in
    :mod:`cv_tailor.profile` inserts the years phrase based on the job ad's
    stated minimum and what the CV supports.
    """
    evidence = _cv_evidence_text(cv)
    fields = {
        "headline": getattr(profile, "headline", "") or "",
        "experience_summary": getattr(profile, "experience_summary", "") or "",
        "ai_engineering_summary": getattr(profile, "ai_engineering_summary", "") or "",
    }
    for i, item in enumerate(getattr(profile, "working_approach", []) or []):
        fields[f"working_approach[{i}]"] = str(item or "")

    reasons: list[str] = []
    for field_name, text in fields.items():
        if not text.strip():
            continue
        ok, reason = check_no_new_entities(text, evidence)
        if not ok:
            reasons.append(f"{field_name}: {reason}")
    return (len(reasons) == 0), reasons
