"""Tests for ATS keyword extraction, matching, and validation."""

from __future__ import annotations

import json
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest

from cv_tailor.keywords import extract_keywords, normalize_keyword, expand_acronyms
from cv_tailor.matching import match_keywords, get_missing_keywords_by_category
from cv_tailor.schemas import (
    JobDescriptionKeywords,
    ATSMatchResult,
    KeywordMatch,
    TailoredCV,
    SkillCategory,
    RoleEntry,
    RoleBullet,
)
from cv_tailor.ats_validate import (
    extract_text_from_docx,
    check_sections,
    check_formatting_issues,
    check_font_consistency,
    check_contact_in_body,
    validate_cv_ats,
)


# Sample CV data for testing
SAMPLE_CV = {
    "personal_information": {
        "full_name": "Jane Doe",
        "phone": "555-123-4567",
        "email": "jane.doe@example.com",
        "linkedin": "https://linkedin.com/in/janedoe",
    },
    "professional_profile": {
        "headline": "Senior Software Engineer",
        "experience_summary": "10+ years building REST APIs and microservices with Java, Spring Boot, and PostgreSQL.",
        "ai_engineering_summary": "Developing AI-native engineering skills.",
        "working_approach": [
            "Applies TDD and CI/CD practices.",
            "Mentors junior engineers.",
        ],
    },
    "personal_skills": [
        "Communication",
        "Problem Solving",
        "Leadership",
    ],
    "technical_skills": {
        "programming_languages": ["Java", "Python", "JavaScript", "SQL"],
        "frameworks": ["Spring Boot", "React", "Django"],
        "databases": ["PostgreSQL", "MySQL", "MongoDB"],
        "cloud_devops": ["AWS", "Docker", "Kubernetes", "Jenkins", "Git", "Terraform"],
        "testing": ["JUnit", "Mockito", "PyTest", "Selenium"],
    },
    "professional_experience": [
        {
            "employer": "Tech Corp",
            "location": "San Francisco, CA",
            "job_title": "Senior Software Engineer",
            "start_date": "2020-01",
            "end_date": "Present",
            "responsibilities_and_achievements": [
                "Built REST APIs using Java 17 and Spring Boot, serving 10M+ requests/day.",
                "Designed CI/CD pipelines with Jenkins and Docker, reducing deploy time by 60%.",
                "Migrated monolith to microservices on Kubernetes (AWS EKS).",
                "Mentored 5 junior engineers, improved code review coverage to 95%.",
            ],
        },
        {
            "employer": "Startup Inc",
            "location": "Remote",
            "job_title": "Software Engineer",
            "start_date": "2018-01",
            "end_date": "2019-12",
            "responsibilities_and_achievements": [
                "Developed full-stack features with React and Node.js.",
                "Implemented PostgreSQL database optimizations, reducing query time by 40%.",
            ],
        },
    ],
    "training_and_enterprise_development_alignment": {
        "ai_native_engineering_and_agentic_workflows": [
            "Anthropic Enablement Training",
            "Full Stack FDE Certification",
        ],
    },
    "education": [
        {
            "qualification": "Bachelor of Science in Computer Science",
            "institution": "University of Technology",
            "location": "Boston, MA",
            "year": "2017",
        },
    ],
}


# Sample job description
SAMPLE_JOB_DESC = """
Senior Java Engineer

We are looking for a Senior Java Engineer to join our team.

Requirements:
- 5+ years of experience with Java 17+
- Strong expertise in Spring Boot and Microservices
- Experience with PostgreSQL and MongoDB
- Proficiency with AWS, Docker, Kubernetes
- CI/CD with Jenkins or GitHub Actions
- Strong knowledge of REST APIs and GraphQL
- Experience with Kafka and Redis is a plus
- Agile/Scrum methodology
- Excellent communication and problem-solving skills

Preferred:
- Kubernetes certification (CKA)
- Experience with Terraform
- Python or Go experience
"""


class TestKeywordNormalization:
    """Tests for keyword normalization and acronym expansion."""

    def test_normalize_keyword(self):
        assert normalize_keyword("Spring Boot") == "spring boot"
        assert normalize_keyword("  CI/CD  ") == "ci/cd"
        assert normalize_keyword("Java 17+") == "java 17+"

    def test_expand_acronyms(self):
        keywords = ["CI/CD", "REST API", "AWS", "Kubernetes", "Java"]
        expanded = expand_acronyms(keywords)

        assert "ci/cd" in expanded
        assert "continuous integration" in expanded["ci/cd"]
        assert "continuous deployment" in expanded["ci/cd"]

        assert "rest api" in expanded
        assert "restful" in expanded["rest api"]

        assert "aws" in expanded
        assert "amazon web services" in expanded["aws"]

        assert "kubernetes" in expanded
        assert "k8s" in expanded["kubernetes"]


class TestKeywordExtraction:
    """Tests for keyword extraction from job descriptions."""

    @patch("cv_tailor.keywords.get_client")
    @patch("cv_tailor.keywords.parse_json_response")
    def test_extract_keywords_structure(self, mock_parse, mock_get_client):
        """Test that extracted keywords have the correct structure."""
        mock_client = MagicMock()
        mock_get_client.return_value = mock_client

        # Mock LLM response
        mock_parse.return_value = JobDescriptionKeywords(
            required_skills=["Java 17", "Spring Boot", "Microservices", "PostgreSQL"],
            preferred_skills=["Kafka", "Redis", "CKA"],
            tools_technologies=["AWS", "Docker", "Kubernetes", "Jenkins", "Git"],
            job_title_keywords=["Senior Java Engineer"],
            certifications=["CKA"],
            methodologies=["Agile", "Scrum", "CI/CD", "TDD"],
            soft_skills=["Communication", "Problem Solving"],
            all_keywords=[],
        )

        result = extract_keywords(SAMPLE_JOB_DESC)

        assert isinstance(result, JobDescriptionKeywords)
        assert "Java 17" in result.required_skills
        assert "Spring Boot" in result.required_skills
        assert "AWS" in result.tools_technologies
        assert "CKA" in result.certifications
        assert "Agile" in result.methodologies
        assert "Communication" in result.soft_skills
        # all_keywords should be populated
        assert len(result.all_keywords) > 0


class TestKeywordMatching:
    """Tests for matching job keywords against CV evidence."""

    def test_match_keywords_basic(self):
        """Test basic keyword matching against CV."""
        job_kw = JobDescriptionKeywords(
            required_skills=["Java", "Spring Boot", "PostgreSQL"],
            preferred_skills=["Kafka", "Redis"],
            tools_technologies=["AWS", "Docker", "Kubernetes", "Jenkins"],
            job_title_keywords=["Senior Java Engineer"],
            certifications=["CKA"],
            methodologies=["Agile", "CI/CD", "TDD"],
            soft_skills=["Communication", "Leadership"],
            all_keywords=[],
        )
        # Build all_keywords
        all_kw = set()
        for field in [
            "required_skills", "preferred_skills", "tools_technologies",
            "job_title_keywords", "certifications", "methodologies", "soft_skills"
        ]:
            all_kw.update(getattr(job_kw, field, []))
        job_kw.all_keywords = sorted(all_kw)

        result = match_keywords(job_kw, SAMPLE_CV)

        assert isinstance(result, ATSMatchResult)
        assert result.total_count == len(job_kw.all_keywords)
        assert result.matched_count <= result.total_count
        assert 0 <= result.match_score <= 100

        # Check that known CV skills are matched
        matched = set(result.matched_keywords)
        assert "Java" in matched
        assert "Spring Boot" in matched
        assert "PostgreSQL" in matched
        assert "AWS" in matched
        assert "Docker" in matched

        # Check missing keywords
        missing = set(result.missing_keywords)
        assert "CKA" in missing  # Not in CV
        assert "Kafka" in missing  # Not in CV

    def test_match_keywords_acronym_handling(self):
        """Test that acronyms are matched correctly."""
        job_kw = JobDescriptionKeywords(
            required_skills=["CI/CD", "REST API"],
            preferred_skills=[],
            tools_technologies=["AWS", "K8s"],
            job_title_keywords=[],
            certifications=[],
            methodologies=["TDD"],
            soft_skills=[],
            all_keywords=["CI/CD", "REST API", "AWS", "K8s", "TDD"],
        )

        result = match_keywords(job_kw, SAMPLE_CV)

        matched = set(result.matched_keywords)
        # CI/CD should match "CI/CD" in CV
        assert "CI/CD" in matched or "Continuous Integration" in matched
        # REST API should match "REST APIs" in CV
        assert "REST API" in matched or "REST APIs" in matched
        # AWS should match
        assert "AWS" in matched

    def test_get_missing_keywords_by_category(self):
        """Test grouping missing keywords by category."""
        job_kw = JobDescriptionKeywords(
            required_skills=["Java", "Spring Boot", "PostgreSQL", "CKA"],
            preferred_skills=["Kafka"],
            tools_technologies=["AWS", "Docker"],
            job_title_keywords=["Senior Java Engineer"],
            certifications=["CKA"],
            methodologies=["Agile", "CI/CD"],
            soft_skills=["Communication"],
            all_keywords=[],
        )
        all_kw = set()
        for field in [
            "required_skills", "preferred_skills", "tools_technologies",
            "job_title_keywords", "certifications", "methodologies", "soft_skills"
        ]:
            all_kw.update(getattr(job_kw, field, []))
        job_kw.all_keywords = sorted(all_kw)

        match_result = match_keywords(job_kw, SAMPLE_CV)
        missing_by_cat = get_missing_keywords_by_category(match_result, job_kw)

        # CKA should be in required_skills missing
        assert "required_skills" in missing_by_cat
        assert "CKA" in missing_by_cat["required_skills"]
        # Kafka should be in preferred_skills missing
        assert "preferred_skills" in missing_by_cat
        assert "Kafka" in missing_by_cat["preferred_skills"]


class TestATSValidation:
    """Tests for ATS validation of generated CVs."""

    def test_check_sections_standard(self):
        """Test section detection in ATS-friendly CV text."""
        cv_text = """
        Jane Doe
        555-123-4567 | jane.doe@example.com | linkedin.com/in/janedoe

        Professional Summary
        Experienced software engineer with 10+ years...

        Technical Skills
        Programming Languages: Java, Python
        Frameworks: Spring Boot, React

        Professional Experience
        Senior Software Engineer | Tech Corp | San Francisco, CA | Jan 2020 - Present
        • Built REST APIs using Java and Spring Boot

        Education
        Bachelor of Science in Computer Science — University of Technology, Boston, MA (2017)
        """

        found, missing, order_correct = check_sections(cv_text)

        assert "Professional Summary" in found
        assert "Technical Skills" in found
        assert "Professional Experience" in found
        assert "Education" in found
        assert order_correct is True

    def test_check_sections_wrong_order(self):
        """Test section order detection."""
        cv_text = """
        Jane Doe

        Education
        Bachelor of Science...

        Professional Experience
        Senior Engineer...

        Professional Summary
        Experienced...

        Technical Skills
        Java, Python...
        """

        found, missing, order_correct = check_sections(cv_text)

        assert order_correct is False  # Education before Experience before Summary

    def test_check_formatting_issues_clean(self):
        """Test that clean CV has no formatting issues."""
        cv_text = "Jane Doe\nProfessional Summary\nExperienced engineer.\nTechnical Skills\nJava, Python"
        has_tables, has_images, has_columns, has_hf = check_formatting_issues(cv_text)
        assert has_tables is False
        assert has_images is False
        assert has_columns is False
        assert has_hf is False

    def test_check_formatting_issues_with_table(self):
        """Test table detection."""
        cv_text = "Jane Doe\n[TABLE CELL] Java | Python"
        has_tables, has_images, has_columns, has_hf = check_formatting_issues(cv_text)
        assert has_tables is True

    def test_check_contact_in_body(self):
        """Test contact details detection in body."""
        cv_text = "Jane Doe\n555-123-4567 | jane.doe@example.com | linkedin.com/in/janedoe"
        assert check_contact_in_body(cv_text) is True

        cv_text_no_contact = "Jane Doe\nProfessional Summary\nExperienced engineer."
        assert check_contact_in_body(cv_text_no_contact) is False

    def test_check_font_consistency(self, tmp_path):
        """Test font consistency check."""
        from docx import Document
        from docx.shared import Pt

        doc = Document()
        style = doc.styles["Normal"]
        style.font.name = "Calibri"
        style.font.size = Pt(10)

        p = doc.add_paragraph("Test")
        p.runs[0].font.name = "Calibri"
        p.runs[0].font.size = Pt(10)

        path = tmp_path / "test_font.docx"
        doc.save(str(path))

        assert check_font_consistency(str(path)) is True

    def test_check_font_consistency_non_standard(self, tmp_path):
        """Test font consistency with non-standard font."""
        from docx import Document
        from docx.shared import Pt

        doc = Document()
        p = doc.add_paragraph("Test")
        p.runs[0].font.name = "Comic Sans MS"
        p.runs[0].font.size = Pt(10)

        path = tmp_path / "test_font_bad.docx"
        doc.save(str(path))

        assert check_font_consistency(str(path)) is False


class TestATSValidationIntegration:
    """Integration tests for full ATS validation."""

    def test_validate_cv_ats_passing(self, tmp_path):
        """Test validation of a well-formed ATS CV."""
        from cv_tailor.render import render
        from cv_tailor.schemas import TailoredCV, SkillCategory, RoleEntry, RoleBullet

        draft = TailoredCV(
            name="Jane Doe",
            phone="555-123-4567",
            email="jane.doe@example.com",
            linkedin="https://linkedin.com/in/janedoe",
            headline="Senior Software Engineer",
            profile_text="Experienced software engineer with 10+ years building REST APIs and microservices using Java, Spring Boot, and PostgreSQL.",
            personal_skills=["Communication", "Problem Solving"],
            skills=[
                SkillCategory(heading="Programming Languages", skills=["Java", "Python"], relevance_score=2),
                SkillCategory(heading="Frameworks", skills=["Spring Boot", "React"], relevance_score=2),
                SkillCategory(heading="Databases", skills=["PostgreSQL", "MongoDB"], relevance_score=1),
                SkillCategory(heading="Cloud & DevOps", skills=["AWS", "Docker", "Kubernetes", "Jenkins", "Git"], relevance_score=2),
            ],
            experience=[
                RoleEntry(
                    employer="Tech Corp",
                    location="San Francisco, CA",
                    job_title="Senior Software Engineer",
                    start_date="2020-01",
                    end_date="Present",
                    bullets=[
                        RoleBullet(text="Built REST APIs using Java 17 and Spring Boot, serving 10M+ requests/day.", source_id="exp[0].bullets[0]", source_text="Built REST APIs..."),
                        RoleBullet(text="Designed CI/CD pipelines with Jenkins and Docker, reducing deploy time by 60%.", source_id="exp[0].bullets[1]", source_text="Designed CI/CD..."),
                    ],
                    relevance_score=2,
                ),
            ],
            education=[{"qualification": "BS Computer Science", "institution": "University of Technology", "location": "Boston, MA", "year": "2017"}],
            ai_training=[],
            source_file="test.txt",
        )

        docx_path = tmp_path / "test_cv.docx"
        render(draft, str(docx_path))

        # Create a simple match result for testing
        from cv_tailor.schemas import JobDescriptionKeywords, ATSMatchResult, KeywordMatch
        job_kw = JobDescriptionKeywords(
            required_skills=["Java", "Spring Boot", "PostgreSQL", "AWS", "Docker"],
            preferred_skills=["Kubernetes", "Kafka"],
            tools_technologies=["Jenkins", "Git", "Terraform"],
            job_title_keywords=["Senior Software Engineer"],
            certifications=[],
            methodologies=["Agile", "CI/CD", "TDD"],
            soft_skills=["Communication", "Problem Solving"],
            all_keywords=[],
        )
        all_kw = set()
        for field in [
            "required_skills", "preferred_skills", "tools_technologies",
            "job_title_keywords", "certifications", "methodologies", "soft_skills"
        ]:
            all_kw.update(getattr(job_kw, field, []))
        job_kw.all_keywords = sorted(all_kw)

        match_result = match_keywords(job_kw, SAMPLE_CV)

        validation = validate_cv_ats(
            str(docx_path),
            "jobs/test.txt",
            job_text=SAMPLE_JOB_DESC,
            cv_data=SAMPLE_CV,
        )

        # Should pass basic checks
        assert validation.contact_in_body is True
        assert validation.font_consistent is True
        assert validation.has_tables is False
        assert validation.has_images is False
        assert validation.has_columns is False
        assert "Professional Summary" in validation.sections_found
        assert "Technical Skills" in validation.sections_found
        assert "Professional Experience" in validation.sections_found
        assert "Education" in validation.sections_found


if __name__ == "__main__":
    pytest.main([__file__, "-v"])