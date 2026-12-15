"""CV Tailor CLI package.

ATS-friendly CV generation pipeline:
- analyse: Extract job requirements
- match: Match requirements to CV evidence
- write: Draft tailored CV
- ats_keywords: Extract and match job keywords
- ats_rewrite: Optimize CV content with job keywords
- review: Fact-check and refine
- render: Generate ATS-friendly DOCX/PDF
- validate: Validate against ATS requirements
"""

from cv_tailor.keywords import extract_keywords, normalize_keyword, expand_acronyms
from cv_tailor.matching import match_keywords, get_missing_keywords_by_category
from cv_tailor.ats_rewrite import apply_ats_optimization
from cv_tailor.ats_validate import validate_cv_ats, generate_ats_report

__all__ = [
    "extract_keywords",
    "normalize_keyword",
    "expand_acronyms",
    "match_keywords",
    "get_missing_keywords_by_category",
    "apply_ats_optimization",
    "validate_cv_ats",
    "generate_ats_report",
]
