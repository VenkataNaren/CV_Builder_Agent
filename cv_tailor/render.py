"""Render a TailoredCV to an ATS-friendly .docx file using python-docx.

ATS-Friendly Layout (single column, standard sections, no tables/columns/images):
1. Name (large, bold)
2. Contact details in body (phone, email, LinkedIn)
3. Professional Summary / Profile
4. Technical Skills (categorized, comma-separated)
5. Professional Experience (reverse chronological, with dates MMM YYYY)
6. Education
7. Certifications (if any)
8. Projects (if any)

Standard fonts: Calibri 10-12pt. No headers/footers for key content.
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


def _add_heading(doc, text: str, size: int = 12, space_before: int = 12, space_after: int = 4):
    """Add a standard ATS section heading."""
    p = doc.add_paragraph()
    p.space_before = Pt(space_before)
    p.space_after = Pt(space_after)
    p.paragraph_format.line_spacing = 1.0
    run = p.add_run(text)
    run.bold = True
    run.font.size = Pt(size)
    run.font.name = "Calibri"
    run.font.color.rgb = RGBColor(0x1F, 0x4E, 0x79)  # Dark blue
    return p


def _add_body_paragraph(doc, text: str, size: int = 10, bold: bool = False, space_after: int = 4):
    p = doc.add_paragraph()
    p.space_after = Pt(space_after)
    p.paragraph_format.line_spacing = 1.15
    run = p.add_run(text)
    run.font.size = Pt(size)
    run.font.name = "Calibri"
    run.bold = bold
    return p


def _add_bullet(doc, text: str, size: int = 10, space_after: int = 2, bold_prefix: str | None = None):
    """Add a bullet point. Optionally bold a prefix (e.g., action verb)."""
    p = doc.add_paragraph(style="List Bullet")
    p.space_after = Pt(space_after)
    p.paragraph_format.line_spacing = 1.15
    p.paragraph_format.left_indent = Inches(0.25)

    if bold_prefix and text.startswith(bold_prefix):
        run = p.add_run(bold_prefix)
        run.bold = True
        run.font.size = Pt(size)
        run.font.name = "Calibri"
        run2 = p.add_run(text[len(bold_prefix):])
        run2.font.size = Pt(size)
        run2.font.name = "Calibri"
    else:
        run = p.add_run(text)
        run.font.size = Pt(size)
        run.font.name = "Calibri"
    return p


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


def render(draft: TailoredCV, output_path: str | None = None) -> str:
    """Build an ATS-friendly .docx from the TailoredCV.

    Returns the output path.
    """
    doc = Document()

    # Configure default style - Calibri 10pt
    style = doc.styles["Normal"]
    style.font.name = "Calibri"
    style.font.size = Pt(10)
    style.paragraph_format.space_after = Pt(4)
    style.paragraph_format.line_spacing = 1.15

    # Configure List Bullet style
    bullet_style = doc.styles["List Bullet"]
    bullet_style.font.name = "Calibri"
    bullet_style.font.size = Pt(10)
    bullet_style.paragraph_format.space_after = Pt(2)
    bullet_style.paragraph_format.line_spacing = 1.15
    bullet_style.paragraph_format.left_indent = Inches(0.25)

    # Remove headers/footers (ATS best practice)
    for section in doc.sections:
        section.header.is_linked_to_previous = False
        section.footer.is_linked_to_previous = False
        # Clear header/footer content
        for p in section.header.paragraphs:
            p.clear()
        for p in section.footer.paragraphs:
            p.clear()

    # --- 1. Name ---
    name_p = doc.add_paragraph()
    name_p.alignment = WD_ALIGN_PARAGRAPH.LEFT
    name_p.space_after = Pt(2)
    name_run = name_p.add_run(draft.name)
    name_run.bold = True
    name_run.font.size = Pt(18)
    name_run.font.name = "Calibri"
    name_run.font.color.rgb = RGBColor(0x1F, 0x4E, 0x79)

    # --- 2. Contact details in body ---
    contact_parts = []
    if draft.phone:
        contact_parts.append(draft.phone)
    if draft.email:
        contact_parts.append(draft.email)
    if draft.linkedin:
        contact_parts.append(draft.linkedin)

    if contact_parts:
        cp = doc.add_paragraph()
        cp.space_after = Pt(6)
        cp.paragraph_format.line_spacing = 1.0
        for i, part in enumerate(contact_parts):
            if i > 0:
                sep = cp.add_run("  |  ")
                sep.font.size = Pt(9)
                sep.font.name = "Calibri"
            if part.startswith("http"):
                hyperlink = _add_hyperlink(doc, part, part, size=9)
                cp._p.append(hyperlink)
            else:
                run = cp.add_run(part)
                run.font.size = Pt(9)
                run.font.name = "Calibri"

    # --- 3. Professional Summary ---
    if draft.profile_text:
        _add_heading(doc, "Professional Summary")
        _add_body_paragraph(doc, draft.profile_text, size=10)

    # --- 4. Technical Skills ---
    if draft.skills:
        _add_heading(doc, "Technical Skills")
        for cat in draft.skills:
            if not cat.skills:
                continue
            skills_line = ", ".join(cat.skills)
            sp = doc.add_paragraph()
            sp.space_before = Pt(0)
            sp.space_after = Pt(1)
            sp.paragraph_format.line_spacing = 1.0
            hrun = sp.add_run(cat.heading + ": ")
            hrun.bold = True
            hrun.font.size = Pt(10)
            hrun.font.name = "Calibri"
            srun = sp.add_run(skills_line)
            srun.font.size = Pt(10)
            srun.font.name = "Calibri"

    # --- 5. Professional Experience ---
    if draft.experience:
        _add_heading(doc, "Professional Experience")
        for role in draft.experience:
            # Role header line: Title | Employer | Location | Dates
            rp = doc.add_paragraph()
            rp.space_before = Pt(8)
            rp.space_after = Pt(1)
            rp.paragraph_format.line_spacing = 1.0

            title_run = rp.add_run(role.job_title)
            title_run.bold = True
            title_run.font.size = Pt(11)
            title_run.font.name = "Calibri"

            if role.employer:
                emp_run = rp.add_run(f" | {role.employer}")
                emp_run.font.size = Pt(11)
                emp_run.font.name = "Calibri"

            if role.location:
                loc_run = rp.add_run(f" | {role.location}")
                loc_run.font.size = Pt(11)
                loc_run.font.name = "Calibri"

            start = _format_date(role.start_date)
            end = _format_date(role.end_date)
            date_run = rp.add_run(f" | {start} - {end}")
            date_run.font.size = Pt(11)
            date_run.font.name = "Calibri"
            date_run.italic = True

            # Bullets
            for bullet in role.bullets:
                _add_bullet(doc, bullet.text, size=10, space_after=1)

    # --- 6. Education ---
    if draft.education:
        _add_heading(doc, "Education")
        for edu in draft.education:
            ep = doc.add_paragraph()
            ep.space_after = Pt(2)
            ep.paragraph_format.line_spacing = 1.0

            qual = edu.get("qualification", "")
            inst = edu.get("institution", "")
            loc = edu.get("location", "")
            year = edu.get("year", "")

            if qual:
                eq_run = ep.add_run(qual)
                eq_run.bold = True
                eq_run.font.size = Pt(10)
                eq_run.font.name = "Calibri"

            parts = []
            if inst:
                parts.append(inst)
            if loc:
                parts.append(loc)
            if year:
                parts.append(str(year))

            if parts:
                inst_run = ep.add_run(" — " + ", ".join(parts))
                inst_run.font.size = Pt(10)
                inst_run.font.name = "Calibri"

    # --- 7. Certifications (if any) ---
    certifications = draft.education  # Could be extended
    # Could add a separate certifications field to TailoredCV

    # --- 8. Projects (if any) ---
    # Could add a projects field to TailoredCV

    if output_path is None:
        output_path = "output/tailored_cv.docx"

    doc.save(output_path)
    return output_path


def render_to_pdf(docx_path: str, pdf_path: str | None = None) -> str:
    """Convert DOCX to text-based PDF using LibreOffice (if available).

    Returns the PDF path.
    """
    import subprocess
    from pathlib import Path

    if pdf_path is None:
        pdf_path = str(Path(docx_path).with_suffix(".pdf"))

    try:
        # Use LibreOffice headless conversion
        result = subprocess.run(
            ["libreoffice", "--headless", "--convert-to", "pdf", "--outdir", str(Path(docx_path).parent), docx_path],
            capture_output=True,
            text=True,
            timeout=60,
        )
        if result.returncode == 0:
            return pdf_path
        else:
            raise RuntimeError(f"LibreOffice conversion failed: {result.stderr}")
    except FileNotFoundError:
        raise RuntimeError("LibreOffice not installed. Install with: apt-get install libreoffice")
    except Exception as e:
        raise RuntimeError(f"PDF conversion failed: {e}")
