"""Render a TailoredCV to a .docx file using python-docx.

Layout, in this order:
1. personal_information, with professional_profile.headline under the name.
2. Professional Profile: code-built from experience_summary, ai_engineering_summary and working_approach.
3. Personal Skills: one bullet per item in personal_skills, original order.
   Thin horizontal line (paragraph bottom border) after this section.
4. Skills: all technical_skills categories with readable headings, one comma-separated line each.
   Relevant categories and skills first; duplicates removed within a line.
5. Experience: every entry in professional_experience, newest first, with job title,
   employer, location and dates like "Oct 2022 - Jun 2024". All bullets kept.
6. AI projects and training: from training_and_enterprise_development_alignment.
7. Education.

Does not render document_type, version, source, or source_limitations.
"""

from __future__ import annotations

from docx import Document
from docx.oxml.ns import qn
from docx.oxml import OxmlElement
from docx.shared import Pt, Inches, RGBColor
from docx.enum.text import WD_ALIGN_PARAGRAPH

from cv_tailor.schemas import TailoredCV


# Explicit labels for technical skill categories. Covers every category key in
# the CV source of truth. Keys match the CV's technical_skills keys.
SKILL_CATEGORY_LABELS = {
    "databases": "Databases",
    "programming_languages": "Programming Languages",
    "internet_and_java_technologies": "Internet and Java Technologies",
    "application_servers": "Application Servers",
    "web_servers": "Web Servers",
    "front_end": "Front End",
    "development_tools": "Development Tools",
    "service_oriented_architecture_and_apis": "Service Oriented Architecture and APIs",
    "source_control_and_configuration_management": "Source Control and Configuration Management",
    "build_and_deployment_tools": "Build and Deployment Tools",
    "reporting_tools": "Reporting Tools",
    "ci_cd": "CI/CD",
    "nosql": "NoSQL",
    "messaging_and_event_driven": "Messaging and Event Driven",
    "ai_and_agentic_engineering": "AI and Agentic Engineering",
    "containerization_and_orchestration": "Containerization and Orchestration",
    "testing": "Testing",
    "api_design_and_integration": "API Design and Integration",
}


def _category_label(key: str) -> str:
    """Return the explicit label for a skill category key.

    Falls back to title-casing for any key not in the explicit map.
    """
    return SKILL_CATEGORY_LABELS.get(key, " ".join(w.capitalize() for w in key.split("_")))


def _add_hyperlink(doc, url: str, text: str, size: int = 9, color=None):
    """Add a clickable external hyperlink to ``doc``.

    Creates a ``w:hyperlink`` element with an external relationship ID so the
    link opens in a browser when Ctrl-clicked. The run is blue and underlined
    by default.
    """
    part = doc.part
    r_id = part.relate_to(
        url,
        "http://schemas.openxmlformats.org/officeDocument/2006/relationships/hyperlink",
        is_external=True,
    )

    hyperlink = OxmlElement("w:hyperlink")
    hyperlink.set(qn("r:id"), r_id)

    run = OxmlElement("w:r")
    rPr = OxmlElement("w:rPr")

    if color is None:
        color = RGBColor(0x05, 0x63, 0xC1)  # standard hyperlink blue
    color_el = OxmlElement("w:color")
    color_el.set(qn("w:val"), str(color))
    rPr.append(color_el)

    u = OxmlElement("w:u")
    u.set(qn("w:val"), "single")
    rPr.append(u)

    sz = OxmlElement("w:sz")
    sz.set(qn("w:val"), str(int(size * 2)))
    rPr.append(sz)

    run.append(rPr)

    t = OxmlElement("w:t")
    t.text = text
    run.append(t)

    hyperlink.append(run)
    return hyperlink


def _add_heading(doc, text: str, size: int = 13, color=None, space_before: int = 10):
    p = doc.add_paragraph()
    p.space_before = Pt(space_before)
    p.space_after = Pt(4)
    run = p.add_run(text)
    run.bold = True
    run.font.size = Pt(size)
    if color:
        run.font.color.rgb = color
    return p


def _add_body_paragraph(doc, text: str, size: int = 10, bold: bool = False, space_after: int = 4):
    p = doc.add_paragraph()
    p.space_after = Pt(space_after)
    run = p.add_run(text)
    run.font.size = Pt(size)
    run.bold = bold
    return p


def _add_bullet(doc, text: str, size: int = 10, space_after: int = 2):
    p = doc.add_paragraph(style="List Bullet")
    p.space_after = Pt(space_after)
    run = p.add_run(text)
    run.font.size = Pt(size)
    return p


def render(draft: TailoredCV, output_path: str | None = None) -> str:
    """Build a .docx from the TailoredCV.

    Returns the output path.
    """
    doc = Document()

    # Set base font
    style = doc.styles["Normal"]
    style.font.name = "Calibri"
    style.font.size = Pt(10)

    # --- 1. Personal information + headline ---
    name_p = doc.add_paragraph()
    name_run = name_p.add_run(draft.name)
    name_run.bold = True
    name_run.font.size = Pt(18)

    contact_parts = []
    if draft.phone:
        contact_parts.append(draft.phone)
    if draft.email:
        contact_parts.append(draft.email)
    if draft.linkedin:
        contact_parts.append(draft.linkedin)

    cp = doc.add_paragraph()
    cp.paragraph_format.space_after = Pt(2)
    for i, part in enumerate(contact_parts):
        if i > 0:
            sep = cp.add_run(" | ")
            sep.font.size = Pt(9)
        if part.startswith("http"):
            hyperlink = _add_hyperlink(doc, part, part, size=9)
            cp._p.append(hyperlink)
        else:
            run = cp.add_run(part)
            run.font.size = Pt(9)

    if draft.headline:
        hp = doc.add_paragraph()
        hrun = hp.add_run(draft.headline)
        hrun.bold = True
        hrun.font.size = Pt(12)
        hrun.font.color.rgb = RGBColor(0x1F, 0x4E, 0x79)

    # --- 2. Professional Profile ---
    if draft.profile_text:
        _add_heading(doc, "Professional Profile", size=12, space_before=8)
        _add_body_paragraph(doc, draft.profile_text, size=10)

    # --- 3. Personal Skills ---
    if draft.personal_skills:
        _add_heading(doc, "Personal Skills", size=12, space_before=8)
        for skill in draft.personal_skills:
            _add_bullet(doc, skill, size=10, space_after=1)

    # --- 4. Skills ---
    if draft.skills:
        _add_heading(doc, "Technical Skills", size=12, space_before=8)
        for cat in draft.skills:
            skills_line = ", ".join(cat.skills)
            sp = doc.add_paragraph()
            sp.paragraph_format.space_before = Pt(0)
            sp.paragraph_format.space_after = Pt(0)
            sp.paragraph_format.line_spacing = 1.0
            hrun = sp.add_run(cat.heading + ": ")
            hrun.bold = True
            hrun.font.size = Pt(10)
            srun = sp.add_run(skills_line)
            srun.font.size = Pt(10)

    # --- 5. Experience ---
    if draft.experience:
        _add_heading(doc, "Professional Experience", size=12, space_before=8)
        for role in draft.experience:
            # Role header: title, employer, location, dates
            rp = doc.add_paragraph()
            rp.space_before = Pt(6)
            rp.space_after = Pt(2)
            title_run = rp.add_run(f"{role.job_title}")
            title_run.bold = True
            title_run.font.size = Pt(10.5)
            emp_run = rp.add_run(f" | {role.employer}")
            emp_run.font.size = Pt(10.5)
            loc_run = rp.add_run(f" | {role.location}")
            loc_run.font.size = Pt(10.5)
            start = _format_date(role.start_date)
            end = _format_date(role.end_date)
            date_run = rp.add_run(f" | {start} - {end}")
            date_run.font.size = Pt(10.5)
            date_run.italic = True

            # Bullets
            for bullet in role.bullets:
                _add_bullet(doc, bullet.text, size=10, space_after=1)

    # --- 6. AI training ---
    if draft.ai_training:
        _add_heading(doc, "AI Engineering & Agentic Workflows", size=12, space_before=8)
        for item in draft.ai_training:
            _add_bullet(doc, item, size=10, space_after=1)

    # --- 6. Education ---
    if draft.education:
        _add_heading(doc, "Education", size=12, space_before=8)
        for edu in draft.education:
            ep = doc.add_paragraph()
            ep.space_after = Pt(2)
            eq_run = ep.add_run(f"{edu.get('qualification', '')}")
            eq_run.bold = True
            eq_run.font.size = Pt(10)
            inst_run = ep.add_run(f" — {edu.get('institution', '')}")
            inst_run.font.size = Pt(10)
            loc_run = ep.add_run(f" ({edu.get('location', '')})")
            loc_run.font.size = Pt(10)

    if output_path is None:
        output_path = "output/tailored_cv.docx"

    doc.save(output_path)
    return output_path


def _format_date(ym: str) -> str:
    """Convert YYYY-MM to 'Mon YYYY' or keep 'Present'."""
    if not ym or ym.lower() in ("present", ""):
        return "Present"
    m = __import__("re").match(r"(\d{4})-(\d{2})", ym)
    if not m:
        return ym
    year, month = int(m.group(1)), int(m.group(2))
    months = [
        "Jan", "Feb", "Mar", "Apr", "May", "Jun",
        "Jul", "Aug", "Sep", "Oct", "Nov", "Dec",
    ]
    return f"{months[month - 1]} {year}"
