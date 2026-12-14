"""Pytest fixtures: fake model and fake CV data."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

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
        "ai_engineering_summary": "",
        "working_approach": ["Takes ownership of technical outcomes."],
    },
    "personal_skills": ["Mentoring"],
    "technical_skills": {
        "databases": ["Oracle", "MS SQL Server"],
        "programming_languages": ["Java", "Python"],
    },
    "training_and_enterprise_development_alignment": {},
    "professional_experience": [
        {
            "employer": "Accenture",
            "location": "Auckland, New Zealand",
            "job_title": "Software Engineer",
            "start_date": "2022-10",
            "end_date": "Present",
            "responsibilities_and_achievements": [
                "Built backend services using Java 17 and Spring Boot.",
                "Led design of four safety validation rules PRC170-PRC173.",
            ],
            "projects": [],
        }
    ],
    "education": [
        {"qualification": "Bachelor of Technology", "institution": "Uni", "location": "India"}
    ],
    "source_limitations": [],
}


@pytest.fixture
def fake_cv(tmp_path: Path) -> dict[str, Any]:
    return dict(FAKE_CV)


@pytest.fixture
def fake_cv_path(tmp_path: Path, fake_cv: dict[str, Any]) -> Path:
    p = tmp_path / "venkata_narendra_cv_source_of_truth.json"
    p.write_text(__import__("json").dumps(fake_cv), encoding="utf-8")
    return p
