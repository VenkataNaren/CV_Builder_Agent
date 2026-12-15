"""Pydantic schemas for the CV Tailor pipeline.

The pipeline starts from the full CV source of truth. Matching controls
ordering and emphasis only; nothing is deleted.
"""

from __future__ import annotations

from typing import List

from pydantic import BaseModel, Field, confloat


class JobAnalysis(BaseModel):
    """Structured analysis of a job advertisement.

    All fields are derived solely from the job-ad text. Nothing is invented.
    """

    must_have_skills: List[str] = Field(
        default_factory=list,
        description="Skills explicitly required (must-have) by the job ad.",
    )
    nice_to_have_skills: List[str] = Field(
        default_factory=list,
        description="Skills listed as preferred or nice-to-have.",
    )
    keywords: List[str] = Field(
        default_factory=list,
        description="Important keywords and phrases from the ad.",
    )
    seniority: str = Field(
        default="",
        description=(
            "Seniority level implied by the title and requirements "
            "(e.g., intern, junior, mid, senior, lead, staff, principal, director)."
        ),
    )
    minimum_years: int | None = Field(
        default=None,
        description=(
            "Minimum years of experience stated in the job ad, or null if not stated."
        ),
    )
    source_file: str = Field(
        default="", description="Name of the source job-ad file."
    )


class SkillCategory(BaseModel):
    """One technical skills category from the CV, in tailored order."""

    heading: str = Field(
        description="Readable heading for the category (e.g. 'Databases')."
    )
    skills: List[str] = Field(
        description="Skills copied verbatim from the CV, de-duplicated."
    )
    relevance_score: int = Field(
        default=0,
        description="Overlap score with job requirements (higher = more relevant)."
    )


class RoleBullet(BaseModel):
    """One responsibility/achievement bullet from a role."""

    text: str = Field(
        description="Bullet text (original or lightly rephrased by model)."
    )
    source_id: str = Field(
        description="JSON path into the CV source of truth."
    )
    source_text: str = Field(
        description="Original verbatim text from the CV at source_id."
    )


class RoleEntry(BaseModel):
    """One professional experience entry, kept in full from the CV."""

    employer: str = Field(description="Employer name, copied from CV.")
    location: str = Field(description="Location, copied from CV.")
    job_title: str = Field(description="Job title, copied from CV.")
    start_date: str = Field(description="Start date (YYYY-MM), copied from CV.")
    end_date: str = Field(description="End date (YYYY-MM or 'Present'), copied from CV.")
    bullets: List[RoleBullet] = Field(
        description="All responsibility/achievement bullets for this role."
    )
    relevance_score: int = Field(
        default=0,
        description="Overlap score with job requirements (higher = more relevant)."
    )


class TailoredCV(BaseModel):
    """A tailored CV built from the full source CV. Nothing is deleted."""

    # Contact (copied from personal_information)
    name: str = Field(default="")
    phone: str = Field(default="")
    email: str = Field(default="")
    linkedin: str = Field(default="")

    # Headline (copied from professional_profile.headline)
    headline: str = Field(default="")

    # Professional Profile (model-written for the job ad; professional_profile used as background only)
    profile_text: str = Field(default="")
    # JSON paths into the CV supporting each profile field.
    profile_evidence: dict[str, List[str]] = Field(
        default_factory=dict,
        description="JSON paths into the CV source of truth supporting headline, experience_summary, ai_engineering_summary and working_approach.",
    )

    # Personal Skills (copied from personal_information.personal_skills)
    personal_skills: List[str] = Field(default_factory=list)

    # Skills (all categories, reordered by relevance)
    skills: List[SkillCategory] = Field(default_factory=list)

    # Experience (all roles, newest first for ties, reordered by relevance)
    experience: List[RoleEntry] = Field(default_factory=list)

    # AI training (from training_and_enterprise_development_alignment)
    ai_training: List[str] = Field(default_factory=list)

    # Education (copied from education)
    education: List[dict] = Field(default_factory=list)

    # Source job ad
    source_file: str = Field(default="")


class TailoringPlan(BaseModel):
    """Ordering and emphasis plan from job-ad analysis.

    Controls ordering only; nothing is deleted.
    """

    skill_category_order: List[str] = Field(
        default_factory=list,
        description="CV skill category keys sorted by relevance to the job ad."
    )
    experience_order: List[int] = Field(
        default_factory=list,
        description="CV experience role indices sorted by relevance."
    )
    keyword_terms: List[str] = Field(
        default_factory=list,
        description="Keywords extracted from the job ad."
    )
    category_scores: dict[str, int] = Field(
        default_factory=dict,
        description="Relevance score per skill category."
    )
    role_scores: dict[int, int] = Field(
        default_factory=dict,
        description="Relevance score per experience role index."
    )


class Gap(BaseModel):
    """A job requirement with no matching evidence in the CV."""

    requirement: str = Field(description="The unmatched job requirement.")
    reason: str = Field(description="Why no CV evidence was found for this requirement.")


class ReviewIssue(BaseModel):
    """A single issue found by the reviewer for a rephrased bullet."""

    source_id: str = Field(
        description="JSON path of the drafted bullet with the issue."
    )
    issue_type: str = Field(
        description="One of: exaggeration, unsupported_claim, weak_wording."
    )
    description: str = Field(description="Human-readable description of the issue.")
    severity: str = Field(
        description="'high' or 'low'. High = revert to original bullet."
    )


class ReviewResult(BaseModel):
    """Outcome of reviewing rephrased bullets for one role."""

    issues: List[ReviewIssue] = Field(default_factory=list, description="All issues found.")
    source_ids_to_revert: List[str] = Field(
        default_factory=list,
        description="Source IDs that should revert to original CV wording."
    )
    pass_: bool = Field(
        alias="pass",
        description="True if no high-severity issues remain."
    )

    model_config = {"populate_by_name": True}


class MatchResult(BaseModel):
    """Output of the match step: job analysis + tailoring plan."""

    job_analysis: JobAnalysis
    plan: TailoringPlan
    gaps: List[Gap] = Field(default_factory=list, description="Unmatched requirements.")


# ===== ATS-friendly schemas =====

class JobDescriptionKeywords(BaseModel):
    """Structured keywords extracted from a job description."""

    required_skills: List[str] = Field(
        default_factory=list,
        description="Skills explicitly required by the job."
    )
    preferred_skills: List[str] = Field(
        default_factory=list,
        description="Skills listed as preferred/nice-to-have."
    )
    tools_technologies: List[str] = Field(
        default_factory=list,
        description="Tools, frameworks, platforms, technologies mentioned."
    )
    job_title_keywords: List[str] = Field(
        default_factory=list,
        description="Job title and related role keywords."
    )
    certifications: List[str] = Field(
        default_factory=list,
        description="Required or preferred certifications."
    )
    methodologies: List[str] = Field(
        default_factory=list,
        description="Methodologies, practices (e.g., Agile, CI/CD, TDD)."
    )
    soft_skills: List[str] = Field(
        default_factory=list,
        description="Soft skills mentioned (communication, leadership, etc.)."
    )
    all_keywords: List[str] = Field(
        default_factory=list,
        description="Flattened list of all unique keywords for matching."
    )


class KeywordMatch(BaseModel):
    """Result of matching a job keyword against CV evidence."""

    keyword: str
    matched: bool
    cv_evidence: List[str] = Field(default_factory=list)
    match_type: str = Field(description="exact | partial | acronym | none")


class ATSMatchResult(BaseModel):
    """Complete ATS matching result between job description and CV."""

    job_keywords: JobDescriptionKeywords
    keyword_matches: List[KeywordMatch]
    matched_keywords: List[str]
    missing_keywords: List[str]
    match_score: float = Field(description="Percentage of job keywords found in CV (0-100)")
    matched_count: int
    total_count: int


class ATSBullet(BaseModel):
    """An ATS-optimized bullet: action + task + tool/tech + result."""

    original_text: str
    optimized_text: str
    action_verb: str
    tools_tech: List[str]
    has_metric: bool
    keywords_included: List[str]


class ATSValidationResult(BaseModel):
    """Result of validating a generated CV against ATS requirements."""

    file_path: str
    sections_found: List[str]
    sections_missing: List[str]
    sections_order_correct: bool
    has_tables: bool
    has_images: bool
    has_columns: bool
    has_header_footer_content: bool
    font_consistent: bool
    contact_in_body: bool
    keyword_coverage_score: float
    missing_keywords: List[str]
    warnings: List[str]
    passed: bool


class ATSReport(BaseModel):
    """Complete ATS report for a generated CV."""

    cv_file: str
    job_description_file: str
    match_result: ATSMatchResult
    validation_result: ATSValidationResult
    optimized_bullets: List[ATSBullet]
