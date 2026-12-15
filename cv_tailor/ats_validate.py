"""Validate generated CV against ATS requirements.

Extracts text from DOCX/PDF and checks:
- Section presence and order
- No tables, images, columns
- No header/footer key content
- Font consistency
- Contact details in body
- Keyword coverage
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

from cv_tailor.schemas import ATSValidationResult, ATSMatchResult
from cv_tailor.matching import match_keywords
from cv_tailor.keywords import extract_keywords

# Standard ATS-friendly section headings
STANDARD_SECTIONS = [
    "Summary",
    "Professional Summary",
    "Profile",
    "Skills",
    "Technical Skills",
    "Core Competencies",
    "Experience",
    "Professional Experience",
    "Work Experience",
    "Employment History",
    "Education",
    "Certifications",
    "Projects",
    "Publications",
    "Awards",
]

# Keywords that indicate problematic formatting
TABLE_INDICATORS = ["table", "tbl", "grid"]
COLUMN_INDICATORS = ["column", "col ", "multicolumn"]
IMAGE_INDICATORS = ["image", "picture", "graphic", "logo", "photo"]


def extract_text_from_docx(docx_path: str) -> str:
    """Extract all text from a DOCX file."""
    from docx import Document
    doc = Document(docx_path)
    texts = []
    for para in doc.paragraphs:
        if para.text.strip():
            texts.append(para.text.strip())
    # Also check tables (should not exist in ATS-friendly CV)
    for table in doc.tables:
        for row in table.rows:
            for cell in row.cells:
                if cell.text.strip():
                    texts.append(f"[TABLE CELL] {cell.text.strip()}")
    return "\n".join(texts)


def extract_text_from_pdf(pdf_path: str) -> str:
    """Extract all text from a PDF file."""
    try:
        import pdfplumber
        texts = []
        with pdfplumber.open(pdf_path) as pdf:
            for page in pdf.pages:
                text = page.extract_text()
                if text:
                    texts.append(text)
                # Check for tables
                tables = page.extract_tables()
                if tables:
                    for table in tables:
                        for row in table:
                            row_text = " | ".join(str(c) for c in row if c)
                            if row_text.strip():
                                texts.append(f"[TABLE] {row_text}")
        return "\n".join(texts)
    except ImportError:
        return "[pdfplumber not installed]"


def check_sections(text: str) -> tuple[list[str], list[str], bool]:
    """Check for standard sections in correct order.

    Returns (found_sections, missing_sections, order_correct).
    """
    found = []
    missing = []
    text_lower = text.lower()
    section_positions = {}

    for section in STANDARD_SECTIONS:
        # Look for section heading (case insensitive, word boundary)
        pattern = r"\b" + re.escape(section.lower()) + r"\b"
        match = re.search(pattern, text_lower)
        if match:
            found.append(section)
            section_positions[section] = match.start()
        else:
            missing.append(section)

    # Check order - core sections should appear in logical order
    core_order = ["Summary", "Skills", "Experience", "Education"]
    core_found = [s for s in core_order if s in section_positions]
    order_correct = all(
        section_positions[core_found[i]] < section_positions[core_found[i+1]]
        for i in range(len(core_found)-1)
    ) if len(core_found) > 1 else True

    return found, missing, order_correct


def check_formatting_issues(text: str, docx_path: str | None = None) -> tuple[bool, bool, bool, bool]:
    """Check for tables, images, columns, header/footer content.

    Returns (has_tables, has_images, has_columns, has_header_footer_content).
    """
    text_lower = text.lower()

    has_tables = any(indicator in text_lower for indicator in TABLE_INDICATORS)
    has_images = any(indicator in text_lower for indicator in IMAGE_INDICATORS)
    has_columns = any(indicator in text_lower for indicator in COLUMN_INDICATORS)

    # Check header/footer by looking at DOCX structure
    has_header_footer = False
    if docx_path:
        try:
            from docx import Document
            doc = Document(docx_path)
            for section in doc.sections:
                if section.header and any(p.text.strip() for p in section.header.paragraphs):
                    has_header_footer = True
                if section.footer and any(p.text.strip() for p in section.footer.paragraphs):
                    has_header_footer = True
        except Exception:
            pass

    return has_tables, has_images, has_columns, has_header_footer


def check_font_consistency(docx_path: str) -> bool:
    """Check if fonts are consistent (standard fonts only)."""
    try:
        from docx import Document
        doc = Document(docx_path)
        fonts = set()
        sizes = set()
        for para in doc.paragraphs:
            for run in para.runs:
                if run.font.name:
                    fonts.add(run.font.name.lower())
                if run.font.size:
                    sizes.add(round(run.font.size.pt, 1))

        # Check for non-standard fonts
        standard_fonts = {"calibri", "arial", "times new roman", "helvetica", "verdana", "tahoma", "georgia"}
        non_standard = fonts - standard_fonts

        # Check for reasonable size range (10-12pt for body, up to 18 for name)
        size_ok = all(9 <= s <= 18 for s in sizes)

        return len(non_standard) == 0 and size_ok
    except Exception:
        return True  # Assume OK if can't check


def check_contact_in_body(text: str) -> bool:
    """Check if contact details appear in document body (not just header)."""
    # Look for email pattern
    email_pattern = r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Z|a-z]{2,}\b"
    # Look for phone pattern
    phone_pattern = r"\b(?:\+?\d{1,3}[-.\s]?)?(?:\(?\d{3}\)?[-.\s]?)?\d{3}[-.\s]?\d{4}\b"
    # Look for LinkedIn
    linkedin_pattern = r"linkedin\.com/in/"

    has_email = bool(re.search(email_pattern, text))
    has_phone = bool(re.search(phone_pattern, text))
    has_linkedin = bool(re.search(linkedin_pattern, text, re.IGNORECASE))

    return has_email and (has_phone or has_linkedin)


def calculate_keyword_coverage(text: str, match_result: ATSMatchResult) -> tuple[float, list[str]]:
    """Calculate keyword coverage score from match result."""
    # Already computed in match_result
    return match_result.match_score, match_result.missing_keywords


def validate_cv_ats(
    cv_file: str,
    job_description_file: str | None = None,
    job_text: str | None = None,
    cv_data: dict[str, Any] | None = None,
) -> ATSValidationResult:
    """Validate a generated CV against ATS requirements."""
    path = Path(cv_file)

    # Extract text
    if path.suffix.lower() == ".docx":
        text = extract_text_from_docx(cv_file)
    elif path.suffix.lower() == ".pdf":
        text = extract_text_from_pdf(cv_file)
    else:
        text = path.read_text(encoding="utf-8")

    # Check sections
    sections_found, sections_missing, order_correct = check_sections(text)

    # Check formatting
    has_tables, has_images, has_columns, has_header_footer = check_formatting_issues(text, cv_file if path.suffix == ".docx" else None)

    # Check fonts
    font_ok = check_font_consistency(cv_file) if path.suffix == ".docx" else True

    # Check contact in body
    contact_ok = check_contact_in_body(text)

    # Keyword coverage
    keyword_score = 100.0
    missing_kw = []
    if job_text:
        job_kw = extract_keywords(job_text)
        match_result = match_keywords(job_kw, cv_data or {})
        keyword_score, missing_kw = calculate_keyword_coverage(text, match_result)

    # Build warnings
    warnings = []
    if has_tables:
        warnings.append("Tables detected - ATS may not parse correctly")
    if has_images:
        warnings.append("Images/graphics detected - ATS cannot read these")
    if has_columns:
        warnings.append("Column layout detected - use single column")
    if has_header_footer:
        warnings.append("Content in header/footer - move to body")
    if not font_ok:
        warnings.append("Non-standard fonts or inconsistent sizing detected")
    if not contact_ok:
        warnings.append("Contact details missing from document body")
    if not order_correct:
        warnings.append("Section order may not be ATS-optimal")
    if keyword_score < 70:
        warnings.append(f"Low keyword coverage ({keyword_score:.1f}%) - consider adding missing keywords")

    # Overall pass
    passed = (
        not has_tables and
        not has_images and
        not has_columns and
        not has_header_footer and
        font_ok and
        contact_ok and
        order_correct and
        keyword_score >= 50  # Minimum threshold
    )

    return ATSValidationResult(
        file_path=cv_file,
        sections_found=sections_found,
        sections_missing=sections_missing,
        sections_order_correct=order_correct,
        has_tables=has_tables,
        has_images=has_images,
        has_columns=has_columns,
        has_header_footer_content=has_header_footer,
        font_consistent=font_ok,
        contact_in_body=contact_ok,
        keyword_coverage_score=keyword_score,
        missing_keywords=missing_kw,
        warnings=warnings,
        passed=passed,
    )


def generate_ats_report(
    cv_file: str,
    job_description_file: str,
    cv_data: dict[str, Any],
    match_result: ATSMatchResult,
    optimized_bullets: list,
) -> dict:
    """Generate a complete ATS report."""
    validation = validate_cv_ats(cv_file, job_description_file, cv_data=cv_data)

    # Read job description for context
    job_text = Path(job_description_file).read_text(encoding="utf-8") if Path(job_description_file).exists() else ""

    report = {
        "cv_file": cv_file,
        "job_description_file": job_description_file,
        "match_result": match_result.model_dump(),
        "validation_result": validation.model_dump(),
        "optimized_bullets_count": len(optimized_bullets),
        "summary": {
            "ats_passed": validation.passed,
            "keyword_coverage": validation.keyword_coverage_score,
            "matched_keywords": match_result.matched_count,
            "total_keywords": match_result.total_count,
            "missing_keywords_count": len(match_result.missing_keywords),
            "warnings_count": len(validation.warnings),
        },
    }
    return report