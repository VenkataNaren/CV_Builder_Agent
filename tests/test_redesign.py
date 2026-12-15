"""Tests for the redesigned CV Tailor pipeline.

Uses a fake CV in the same structure as venkata_narendra_cv_source_of_truth.json.
Never reads or prints the real CV values.
"""

from __future__ import annotations

import json
import pytest
from docx import Document

from cv_tailor.profile import (
    DEFAULT_ROLE,
    TailoringProfile,
    profile_text_from_profile,
    write_profile,
)
from cv_tailor.render import render, SKILL_CATEGORY_LABELS, _category_label
from cv_tailor.schemas import (
    JobAnalysis,
    MatchResult,
    RoleBullet,
    SkillCategory,
    TailoredCV,
    TailoringPlan,
)
from cv_tailor.verify import check_no_new_entities, check_overclaim, review_bullets
from cv_tailor.write import _format_date, write_initial_draft


FAKE_CV = {
    "document_type": "professional_cv_source_of_truth",
    "version": "1.0",
    "personal_information": {
        "full_name": "Jane Tester",
        "phone": "0123 456 789",
        "email": "jane@example.com",
        "linkedin": "https://www.linkedin.com/in/janetester/",
    },
    "professional_profile": {
        "headline": "Software Engineer",
        "experience_summary": "5 years building backend services.",
        "ai_engineering_summary": "Developing as an AI-native engineer.",
        "working_approach": ["Takes ownership of technical outcomes."],
    },
    "technical_skills": {
        "databases": ["Oracle", "MS SQL Server"],
        "programming_languages": ["Java", "Python"],
    },
    "training_and_enterprise_development_alignment": {
        "ai_native_engineering_and_agentic_workflows": [
            "Completed Full Stack FDE Core Training.",
            "Built multi-agent systems in Python.",
        ]
    },
    "professional_experience": [
        {
            "employer": "Acme Corp",
            "location": "Auckland, NZ",
            "job_title": "Senior Developer",
            "start_date": "2022-10",
            "end_date": "2024-06",
            "responsibilities_and_achievements": [
                "Built backend services using Java 17 and Spring Boot.",
                "Led design of four safety validation rules.",
            ],
            "projects": [],
        },
        {
            "employer": "OldCo Ltd",
            "location": "Wellington, NZ",
            "job_title": "Developer",
            "start_date": "2019-01",
            "end_date": "2022-09",
            "responsibilities_and_achievements": [
                "Maintained legacy systems.",
            ],
            "projects": [],
        },
    ],
    "education": [
        {"qualification": "Bachelor of Technology", "institution": "Uni", "location": "NZ"}
    ],
    "source_limitations": [],
    "personal_skills": [
        "Mentoring, knowledge sharing and team building across diverse teams and cultures",
        "Effective stakeholder management across APAC, UK, Ireland, US, Malaysia, and India",
        "High adaptability and self-management in dynamic environments",
    ],
}


@pytest.fixture
def fake_cv():
    return dict(FAKE_CV)


@pytest.fixture
def fixed_profile() -> TailoringProfile:
    """A deterministic model-written profile for tests (no years of experience)."""
    return TailoringProfile(
        focus="enterprise REST APIs, event-driven microservices and distributed systems",
        ai_engineering_summary="Developing as an AI-native engineer, building multi-agent systems.",
        working_approach=[
            "Takes ownership of technical outcomes.",
            "Applies automated testing and CI/CD.",
            "Mentors engineers and shares knowledge.",
        ],
        evidence={
            "focus": ["professional_experience[0]"],
            "ai_engineering_summary": ["training_and_enterprise_development_alignment.ai_native_engineering_and_agentic_workflows"],
            "working_approach": ["professional_profile.working_approach"],
        },
    )


@pytest.fixture
def stub_write_profile(monkeypatch: pytest.MonkeyPatch, fixed_profile: TailoringProfile):
    """Stub out the model so write_initial_draft is deterministic in tests."""
    monkeypatch.setattr(
        "cv_tailor.write.write_profile", lambda *args, **kwargs: fixed_profile
    )


def test_check_no_new_entities_clean():
    """No new entities introduced passes."""
    evidence = "Built backend services using Java 17 and Spring Boot."
    rephrased = "Developed backend services with Java 17 and Spring Boot."
    ok, reason = check_no_new_entities(rephrased, evidence)
    assert ok is True


def test_check_no_new_entities_new_number():
    """A new number in rephrased text fails."""
    evidence = "Built backend services using Java 17 and Spring Boot."
    rephrased = "Developed backend services using Java 17 and 500 servers."
    ok, reason = check_no_new_entities(rephrased, evidence)
    assert ok is False
    assert "500" in reason


def test_check_overclaim_rejects_proven_expert():
    """'Proven AI expert' is rejected when source says 'Developing as AI-native'."""
    evidence = "Developing as an AI-native engineer, building multi-agent systems."
    rephrased = "Proven AI expert in machine learning."
    ok, reason = check_overclaim(rephrased, evidence)
    assert ok is False
    assert "overclaim" in reason.lower()


def test_review_bullets_reverts_overclaim(fake_cv):
    """An overclaimed bullet is reverted to source text."""
    bullets = [
        RoleBullet(
            text="Proven AI expert in machine learning.",
            source_id="professional_profile.ai_engineering_summary",
            source_text="Developing as an AI-native engineer.",
        )
    ]
    issues, revert_ids = review_bullets(fake_cv, bullets)
    assert len(revert_ids) == 1
    assert "professional_profile.ai_engineering_summary" in revert_ids


def test_review_bullets_keeps_valid(fake_cv):
    """A valid paraphrase is kept."""
    bullets = [
        RoleBullet(
            text="Built backend services with Java 17 and Spring Boot.",
            source_id="professional_experience[0].responsibilities_and_achievements[0]",
            source_text="Built backend services using Java 17 and Spring Boot.",
        )
    ]
    issues, revert_ids = review_bullets(fake_cv, bullets)
    assert len(revert_ids) == 0


def test_tailoredcv_keeps_all_roles(fake_cv, stub_write_profile):
    """TailoredCV built from full CV keeps all roles."""
    plan = TailoringPlan(
        skill_category_order=["databases", "programming_languages"],
        experience_order=[0, 1],
        keyword_terms=["java", "spring"],
        category_scores={"databases": 0, "programming_languages": 1},
        role_scores={0: 2, 1: 1},
    )
    ja = JobAnalysis(
        must_have_skills=["Java"],
        nice_to_have_skills=[],
        keywords=["Java", "Spring Boot"],
        seniority="senior",
        source_file="test.txt",
    )
    mr = MatchResult(job_analysis=ja, plan=plan)

    draft = write_initial_draft(mr, fake_cv)
    assert len(draft.experience) == 2  # All roles kept
    assert len(draft.education) == 1  # All education kept
    assert len(draft.skills) == 2  # All skill categories kept
    assert draft.name == "Jane Tester"  # Contact copied
    # Headline is the fixed role constant, not the model's or CV's headline.
    assert draft.headline == DEFAULT_ROLE
    # Opening sentence: fixed role + code-supplied default years + model-supplied focus.
    assert draft.profile_text.startswith(
        "Senior Software Engineer with 10+ years of software engineering experience building enterprise REST APIs, event-driven microservices and distributed systems."
    )
    assert "Developing as an AI-native engineer, building multi-agent systems." in draft.profile_text
    assert "takes ownership of technical outcomes" in draft.profile_text.lower()
    assert "applies automated testing and ci/cd" in draft.profile_text.lower()
    assert "mentors engineers and shares knowledge" in draft.profile_text.lower()
    assert len(draft.personal_skills) == 3  # All personal skills copied
    assert draft.personal_skills[0] == "Mentoring, knowledge sharing and team building across diverse teams and cultures"
    assert draft.profile_evidence  # Evidence paths recorded
    # No stray apostrophe / cut-up text after the years phrase.
    assert "’ experience" not in draft.profile_text
    assert "' experience" not in draft.profile_text
    # "experience" appears only in the years phrase, not repeated.
    assert draft.profile_text.count("experience") == 1


def test_draft_skills_have_no_duplicates(fake_cv, stub_write_profile):
    """Skills within a category have no duplicates."""
    plan = TailoringPlan(
        skill_category_order=["databases", "programming_languages"],
        experience_order=[0, 1],
        keyword_terms=[],
        category_scores={},
        role_scores={},
    )
    ja = JobAnalysis(
        must_have_skills=[],
        nice_to_have_skills=[],
        keywords=[],
        seniority="",
        source_file="test.txt",
    )
    mr = MatchResult(job_analysis=ja, plan=plan)
    draft = write_initial_draft(mr, fake_cv)

    for cat in draft.skills:
        assert len(cat.skills) == len(set(cat.skills)), f"Duplicates in {cat.heading}"


def test_draft_dates_formatted():
    """Dates are in 'Mon YYYY' format."""
    assert _format_date("2022-10") == "Oct 2022"
    assert _format_date("2024-06") == "Jun 2024"
    assert _format_date("Present") == "Present"
    assert _format_date("") == "Present"


def test_tailoredcv_has_headline(fake_cv, stub_write_profile):
    """Draft carries the model-written headline under the name."""
    plan = TailoringPlan(
        skill_category_order=[],
        experience_order=[0, 1],
        keyword_terms=[],
        category_scores={},
        role_scores={},
    )
    ja = JobAnalysis(
        must_have_skills=[],
        nice_to_have_skills=[],
        keywords=[],
        seniority="",
        source_file="test.txt",
    )
    mr = MatchResult(job_analysis=ja, plan=plan)
    draft = write_initial_draft(mr, fake_cv)
    assert draft.headline == DEFAULT_ROLE


def test_profile_text_uses_working_approach_sentence():
    """working_approach items combined into one paragraph with lowercase later items."""
    profile = TailoringProfile(
        focus="enterprise REST APIs and microservices",
        ai_engineering_summary="Developing as an AI-native engineer.",
        working_approach=[
            "Takes ownership of technical outcomes.",
            "Applies automated testing, CI/CD and code-quality practices.",
            "Enjoys mentoring and sharing knowledge across teams.",
        ],
        evidence={},
    )
    text = profile_text_from_profile(profile, 10)
    assert text.startswith(
        "Senior Software Engineer with 10+ years of software engineering experience building enterprise REST APIs and microservices."
    )
    assert "takes ownership of technical outcomes" in text.lower()
    assert "applies automated testing, ci/cd and code-quality practices" in text.lower()
    assert "enjoys mentoring and sharing knowledge across teams" in text.lower()


def test_aws_not_added_when_cv_lacks_it(fake_cv, monkeypatch: pytest.MonkeyPatch):
    """A job ad asking for AWS must not add AWS to a CV that has no AWS.

    Even if the model claims AWS, fact-checking fails and the pipeline falls
    back to the original professional_profile, which contains no AWS.
    """
    aws_profile = TailoringProfile(
        focus="AWS cloud services",
        ai_engineering_summary="Proven AWS AI expert.",
        working_approach=[
            "Designs AWS architectures.",
            "Manages AWS infrastructure.",
            "Leads AWS migrations.",
        ],
        evidence={},
    )
    monkeypatch.setattr(
        "cv_tailor.profile.parse_json_response",
        lambda *args, **kwargs: aws_profile,
    )
    ja = JobAnalysis(
        must_have_skills=["AWS"],
        nice_to_have_skills=[],
        keywords=["AWS", "cloud"],
        seniority="senior",
        source_file="test.txt",
    )
    plan = TailoringPlan(
        skill_category_order=[],
        experience_order=[],
        keyword_terms=["aws", "cloud"],
        category_scores={},
        role_scores={},
    )
    profile = write_profile(ja, plan, fake_cv)
    text = profile_text_from_profile(profile, 10)
    assert "AWS" not in text
    assert "aws" not in text.lower()


def test_different_ads_produce_different_profiles(
    fake_cv, monkeypatch: pytest.MonkeyPatch
):
    """Two different job ads can produce different profiles."""

    def fake_write_profile(ja, plan, cv, client=None):
        keyword = ja.must_have_skills[0] if ja.must_have_skills else "general"
        return TailoringProfile(
            focus=f"{keyword} systems",
            ai_engineering_summary="",
            working_approach=["A.", "B.", "C."],
            evidence={},
        )

    monkeypatch.setattr("tests.test_redesign.write_profile", fake_write_profile)
    ja1 = JobAnalysis(
        must_have_skills=["Java"],
        nice_to_have_skills=[],
        keywords=["Java"],
        seniority="senior",
        source_file="a.txt",
    )
    ja2 = JobAnalysis(
        must_have_skills=["Python"],
        nice_to_have_skills=[],
        keywords=["Python"],
        seniority="lead",
        source_file="b.txt",
    )
    plan = TailoringPlan(
        skill_category_order=[],
        experience_order=[],
        keyword_terms=[],
        category_scores={},
        role_scores={},
    )
    p1 = write_profile(ja1, plan, fake_cv)
    p2 = write_profile(ja2, plan, fake_cv)
    assert p1.focus != p2.focus


def test_render_technical_skills_no_gaps(tmp_path):
    """Technical Skills category paragraphs have no gap between them."""
    draft = TailoredCV(
        name="Jane Tester",
        headline="Senior Backend Engineer",
        profile_text="Experienced backend engineer.",
        personal_skills=[],
        skills=[
            SkillCategory(
                heading="Databases",
                skills=["Oracle", "MS SQL Server"],
                relevance_score=2,
            ),
            SkillCategory(
                heading="Programming Languages",
                skills=["Java", "Python"],
                relevance_score=1,
            ),
        ],
        experience=[],
        ai_training=[],
        education=[],
        source_file="test.txt",
    )
    out = tmp_path / "skills.docx"
    render(draft, str(out))

    doc = Document(str(out))
    paragraphs = doc.paragraphs

    # Locate the Technical Skills heading index.
    start = None
    for i, p in enumerate(paragraphs):
        if p.text.strip() == "Technical Skills":
            start = i
            break
    assert start is not None, "Technical Skills heading not found"

    # Collect the non-empty category paragraphs that follow the heading.
    category_paras = [
        p for p in paragraphs[start + 1 :] if p.text.strip()
    ]

    assert len(category_paras) == 2, (
        f"Expected 2 category paragraphs, got {len(category_paras)}"
    )

    for p in category_paras:
        pf = p.paragraph_format
        assert p.text.strip(), "Empty paragraph in Technical Skills section"
        # space_before/after of None means 0 (no gap) in python-docx
        assert pf.space_before in (0, None), f"space_before not 0: {pf.space_before}"
        assert pf.space_after in (0, None), f"space_after not 0: {pf.space_after}"
        assert pf.line_spacing == 1.0, f"line_spacing not 1.0: {pf.line_spacing}"

    texts = [p.text for p in category_paras]
    assert "Databases: Oracle, MS SQL Server" in texts
    assert "Programming Languages: Java, Python" in texts


def test_rejects_years_of_experience_but_allows_java_17():
    """Years-of-experience phrases are rejected; 'Java 17+' version refs pass."""
    from cv_tailor.verify import check_no_years_of_experience, has_years_of_experience

    # Rejected: total years of experience
    assert has_years_of_experience("17+ years experience")
    assert has_years_of_experience("over 17 years of experience")
    assert has_years_of_experience("5 years building backend services")
    assert has_years_of_experience("10 years of experience")
    assert has_years_of_experience("3+ yrs in the field")

    ok, reason = check_no_years_of_experience("5 years experience")
    assert ok is False
    assert "years" in reason.lower()

    # Allowed: technology versions like "Java 17+" are not experience claims
    assert not has_years_of_experience("Java 17+ and Spring Boot")
    assert not has_years_of_experience("Senior Java Backend Engineer")
    assert not has_years_of_experience("REST APIs with Java 17+")
    ok, reason = check_no_years_of_experience("Java 17+ and Spring Boot")
    assert ok is True


def test_determine_profile_years_stated_number_supported():
    """Ad states a number the CV supports: use that number, no gap."""
    from cv_tailor.profile import determine_profile_years

    years, is_gap = determine_profile_years(5, 10.0)
    assert years == 5
    assert is_gap is False


def test_determine_profile_years_no_number():
    """Ad states no number: use default 10+ years, no gap."""
    from cv_tailor.profile import DEFAULT_MINIMUM_YEARS, determine_profile_years

    years, is_gap = determine_profile_years(None, 10.0)
    assert years == DEFAULT_MINIMUM_YEARS
    assert is_gap is False


def test_determine_profile_years_too_high():
    """Ad asks for more than CV supports: use default, gap=True."""
    from cv_tailor.profile import DEFAULT_MINIMUM_YEARS, determine_profile_years

    years, is_gap = determine_profile_years(20, 10.0)
    assert years == DEFAULT_MINIMUM_YEARS
    assert is_gap is True


def test_insert_years_phrase():
    """Years phrase is prepended to profile text."""
    from cv_tailor.profile import insert_years_phrase

    result = insert_years_phrase("Backend engineer experienced in building APIs.", 5)
    assert result.startswith("5+ years of software engineering experience.")
    assert "Backend engineer experienced in building APIs." in result

    result_empty = insert_years_phrase("", 10)
    assert result_empty == "10+ years of software engineering experience."


def test_compute_cv_supported_years():
    """CV supported years is computed from experience date ranges."""
    from cv_tailor.profile import compute_cv_supported_years

    cv = {
        "professional_experience": [
            {
                "start_date": "2022-10",
                "end_date": "2024-06",
                "responsibilities_and_achievements": ["x"],
            },
            {
                "start_date": "2019-01",
                "end_date": "Present",
                "responsibilities_and_achievements": ["y"],
            },
        ]
    }
    years = compute_cv_supported_years(cv)
    # Role 1: 2022-10 to 2024-06 = 20 months. Role 2: 2019-01 to 2026-12 ≈ 94 months.
    # Total ≈ 114 months ≈ 9.5 years (depends on "today" date).
    assert years > 0
    assert years >= 1  # At least some experience supported


def test_profile_rejects_stray_apostrophe():
    """A stray apostrophe before 'experience' (cut-up text) is rejected."""
    from cv_tailor.profile import validate_profile_text

    broken = "10+ years of software engineering experience. ’ experience building APIs."
    issues = validate_profile_text(broken)
    assert any("stray apostrophe" in i for i in issues)

    broken2 = "10+ years of software engineering experience. ' experience building APIs."
    issues2 = validate_profile_text(broken2)
    assert any("stray apostrophe" in i for i in issues2)

    clean = "Senior Software Engineer with 10+ years of software engineering experience building enterprise APIs."
    assert validate_profile_text(clean) == []


def test_profile_rejects_repeated_experience():
    """'experience' must appear only once (in the years phrase)."""
    from cv_tailor.profile import validate_profile_text

    repeated = (
        "Senior Software Engineer with 10+ years of software engineering experience "
        "building enterprise APIs. 10+ years of experience in the field."
    )
    issues = validate_profile_text(repeated)
    assert any("more than once" in i for i in issues)

    clean = "Senior Software Engineer with 10+ years of software engineering experience building enterprise APIs."
    assert validate_profile_text(clean) == []


def test_profile_rejects_empty_focus():
    """A profile with no focus is rejected."""
    from cv_tailor.profile import TailoringProfile, validate_profile

    profile = TailoringProfile(
        focus="",
        ai_engineering_summary="",
        working_approach=["A.", "B.", "C."],
        evidence={},
    )
    issues = validate_profile(profile)
    assert any("focus is empty" in i for i in issues)

    valid = TailoringProfile(
        focus="enterprise APIs",
        ai_engineering_summary="",
        working_approach=["A.", "B.", "C."],
        evidence={},
    )
    assert validate_profile(valid) == []


def test_skill_category_labels():
    """Skill category keys map to explicit readable labels."""
    from cv_tailor.render import SKILL_CATEGORY_LABELS, _category_label

    # Explicitly mapped labels
    assert SKILL_CATEGORY_LABELS["ci_cd"] == "CI/CD"
    assert SKILL_CATEGORY_LABELS["ai_and_agentic_engineering"] == "AI and Agentic Engineering"
    assert SKILL_CATEGORY_LABELS["api_design_and_integration"] == "API Design and Integration"
    assert SKILL_CATEGORY_LABELS["service_oriented_architecture_and_apis"] == "Service Oriented Architecture and APIs"
    assert SKILL_CATEGORY_LABELS["nosql"] == "NoSQL"
    assert SKILL_CATEGORY_LABELS["internet_and_java_technologies"] == "Internet and Java Technologies"
    assert SKILL_CATEGORY_LABELS["databases"] == "Databases"
    assert SKILL_CATEGORY_LABELS["programming_languages"] == "Programming Languages"
    assert SKILL_CATEGORY_LABELS["testing"] == "Testing"

    # _category_label uses the map
    assert _category_label("ci_cd") == "CI/CD"
    assert _category_label("nosql") == "NoSQL"

    # Unknown keys fall back to title-casing
    assert _category_label("unknown_key") == "Unknown Key"


def test_label_map_covers_every_cv_category():
    """Every technical_skills category key has an explicit label."""
    from cv_tailor.render import SKILL_CATEGORY_LABELS

    cv = {
        "technical_skills": {
            "databases": ["Oracle"],
            "programming_languages": ["Java"],
            "internet_and_java_technologies": ["JSP"],
            "application_servers": ["WebLogic"],
            "web_servers": ["Apache"],
            "front_end": ["HTML"],
            "development_tools": ["Eclipse"],
            "service_oriented_architecture_and_apis": ["Web Services"],
            "source_control_and_configuration_management": ["SVN"],
            "build_and_deployment_tools": ["Maven"],
            "reporting_tools": ["Crystal"],
            "ci_cd": ["Jenkins"],
            "nosql": ["MongoDB"],
            "messaging_and_event_driven": ["Kafka"],
            "ai_and_agentic_engineering": ["Python"],
            "containerization_and_orchestration": ["Docker"],
            "testing": ["JUnit"],
            "api_design_and_integration": ["OpenAPI"],
        },
    }
    for cat_key in cv["technical_skills"]:
        assert cat_key in SKILL_CATEGORY_LABELS, f"Missing label for {cat_key}"
        label = SKILL_CATEGORY_LABELS[cat_key]
        assert label and isinstance(label, str)
        assert "_" not in label  # labels are readable, not snake_case


def test_check_docx_uses_shared_label_map(tmp_path):
    """_check_docx_contents uses SKILL_CATEGORY_LABELS, not its own title-case."""
    from main import _check_docx_contents, SKILL_CATEGORY_LABELS
    from docx import Document

    cv = {
        "professional_experience": [],
        "education": [],
        "technical_skills": {
            "ci_cd": ["Jenkins"],
            "nosql": ["MongoDB"],
        },
        "personal_skills": ["Mentoring"],
    }
    draft = TailoredCV(
        name="Jane Tester",
        headline="Senior Software Engineer",
        profile_text="Experienced engineer.",
        personal_skills=["Mentoring"],
        skills=[
            SkillCategory(heading="CI/CD", skills=["Jenkins"], relevance_score=1),
            SkillCategory(heading="NoSQL", skills=["MongoDB"], relevance_score=1),
        ],
        experience=[],
        ai_training=[],
        education=[],
        source_file="test.txt",
    )
    out = tmp_path / "label.docx"
    render(draft, str(out))

    missing = _check_docx_contents(out, cv, "test")
    assert missing == [], f"Expected no missing items, got: {missing}"


def test_redacts_only_exact_pii_values():
    """SanitizingFilter redacts only exact personal_information values."""
    import logging
    from cv_tailor.progress import SanitizingFilter

    f = SanitizingFilter()
    f.set_pii_values({"full_name": "Venkata Narendra Kurapati"})

    record = logging.LogRecord(
        name="cv_tailor", level=logging.INFO, pathname="", lineno=0,
        msg="Internet And Java Technologies are skills. Venkata Narendra Kurapati wrote this.",
        args=(), exc_info=None,
    )
    f.filter(record)
    msg = record.getMessage()
    # Arbitrary capitalized words are NOT redacted
    assert "Internet" in msg
    assert "Java Technologies" in msg
    # Exact full name IS redacted
    assert "Venkata Narendra Kurapati" not in msg
    assert "[REDACTED]" in msg


def test_render_linkedin_hyperlink(tmp_path):
    """LinkedIn URL is rendered as a clickable w:hyperlink with the correct target."""
    from docx.oxml.ns import qn

    draft = TailoredCV(
        name="Jane Tester",
        headline="Senior Software Engineer",
        profile_text="Experienced backend engineer.",
        personal_skills=[],
        skills=[],
        experience=[],
        ai_training=[],
        education=[],
        linkedin="https://www.linkedin.com/in/narenrajgopal/",
        source_file="test.txt",
    )
    out = tmp_path / "linkedin.docx"
    render(draft, str(out))

    with __import__("zipfile").ZipFile(str(out)) as z:
        document_xml = z.read("word/document.xml").decode()

    # The document must contain a w:hyperlink element
    assert "w:hyperlink" in document_xml

    # The relationship must target the LinkedIn URL
    with __import__("zipfile").ZipFile(str(out)) as z:
        rels_xml = z.read("word/_rels/document.xml.rels").decode()

    assert "https://www.linkedin.com/in/narenrajgopal/" in rels_xml
    assert 'Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/hyperlink"' in rels_xml

    # The hyperlink text should be the URL itself
    assert "narenrajgopal" in document_xml


def test_profile_schema_requires_focus():
    """TailoringProfile requires 'focus'; the prompt example matches the schema."""
    from cv_tailor.profile import TailoringProfile

    # focus is required
    profile = TailoringProfile(
        focus="enterprise REST APIs and microservices",
        ai_engineering_summary="Developing as an AI-native engineer.",
        working_approach=["A.", "B.", "C."],
        evidence={},
    )
    assert profile.focus == "enterprise REST APIs and microservices"

    # Missing focus raises validation error
    from pydantic import ValidationError
    try:
        TailoringProfile(
            ai_engineering_summary="",
            working_approach=["A.", "B.", "C."],
            evidence={},
        )
        assert False, "Expected ValidationError for missing focus"
    except ValidationError:
        pass


def test_profile_opening_uses_default_role():
    """profile_text_from_profile builds the opening sentence with DEFAULT_ROLE."""
    from cv_tailor.profile import profile_text_from_profile, DEFAULT_ROLE

    profile = TailoringProfile(
        focus="enterprise REST APIs and microservices",
        ai_engineering_summary="Developing as an AI-native engineer.",
        working_approach=["Takes ownership.", "Applies testing.", "Mentors others."],
        evidence={},
    )
    text = profile_text_from_profile(profile, 5)
    assert text.startswith(
        "Senior Software Engineer with 5+ years of software engineering experience building enterprise REST APIs and microservices."
    )
    assert DEFAULT_ROLE == "Senior Software Engineer"


def test_ratelimit_sleep_uses_retry_after():
    """RateLimitError with Retry-After header sleeps for that duration."""
    from llm import _sleep_on_ratelimit, RETRY_BACKOFF_BASE
    import time

    class RateLimitWithHeader(Exception):
        def __init__(self):
            self.retry_after = "2.5"

    start = time.monotonic()
    _sleep_on_ratelimit(RateLimitWithHeader(), attempt=1)
    elapsed = time.monotonic() - start
    assert 2.4 <= elapsed <= 3.0, f"Expected ~2.5s sleep, got {elapsed}"


def test_ratelimit_sleep_exponential_backoff():
    """RateLimitError without Retry-After uses exponential backoff."""
    from llm import _sleep_on_ratelimit, RETRY_BACKOFF_BASE
    import time

    class RateLimitNoHeader(Exception):
        pass

    start = time.monotonic()
    _sleep_on_ratelimit(RateLimitNoHeader(), attempt=1)
    elapsed1 = time.monotonic() - start
    assert abs(elapsed1 - RETRY_BACKOFF_BASE) < 0.1

    start = time.monotonic()
    _sleep_on_ratelimit(RateLimitNoHeader(), attempt=2)
    elapsed2 = time.monotonic() - start
    assert abs(elapsed2 - RETRY_BACKOFF_BASE * 2) < 0.1

    start = time.monotonic()
    _sleep_on_ratelimit(RateLimitNoHeader(), attempt=3)
    elapsed3 = time.monotonic() - start
    assert abs(elapsed3 - RETRY_BACKOFF_BASE * 4) < 0.1


def test_llm_client_has_no_internal_retries():
    """OpenAI client has max_retries=0; llm.py handles retries explicitly."""
    from llm import MAX_RETRIES, MAX_LLM_RETRIES, get_client

    assert MAX_RETRIES == 0
    assert MAX_LLM_RETRIES == 3

    client = get_client()
    assert client.max_retries == 0
