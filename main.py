"""Entry point: python main.py jobs/example.txt

Runs the full ATS-friendly flow:
analyse -> match -> write -> ats_rewrite -> review -> render -> validate

Produces ATS-optimized DOCX (and optionally PDF) with validation report.

Usage:
    python main.py jobs/example.txt [--verbose] [--pdf] [--skip-ats]
"""

from __future__ import annotations

import argparse
import json
import sys
import traceback
from pathlib import Path

from cv_tailor.ats_rewrite import apply_ats_optimization
from cv_tailor.ats_validate import generate_ats_report, validate_cv_ats
from cv_tailor.keywords import extract_keywords
from cv_tailor.match import match_job, save_match
from cv_tailor.matching import match_keywords
from cv_tailor.progress import LOG_DIR, PipelineProgress, setup_logging
from cv_tailor.render import SKILL_CATEGORY_LABELS, render, render_to_pdf
from cv_tailor.schemas import MatchResult, JobAnalysis, TailoringPlan, Gap
from cv_tailor.write import load_cv, save_draft, write_initial_draft
from cv_tailor.verify import review_draft

from llm import get_client, parse_json_response  # noqa: E402


def job_name_from_path(path: str) -> str:
    return Path(path).stem


def _cv_terms(cv_data: dict) -> set[str]:
    """Collect lowercased searchable terms from the CV source of truth.

    Technical skills, job titles and employers are the evidence that supports
    a job-ad keyword. Personal information is deliberately excluded.
    """
    terms: set[str] = set()
    for cat_items in cv_data.get("technical_skills", {}).values():
        for item in cat_items:
            terms.add(item.lower())
            terms.update(item.lower().split())
    for exp in cv_data.get("professional_experience", []):
        terms.add(exp.get("job_title", "").lower())
        terms.add(exp.get("employer", "").lower())
        for bullet in exp.get("responsibilities_and_achievements", []):
            terms.update(bullet.lower().split())
    return {t for t in terms if t}


def _keyword_supported(keyword: str, cv_terms: set[str]) -> bool:
    """Return True if the keyword (or any of its words) is in the CV evidence."""
    key = keyword.lower()
    if key in cv_terms:
        return True
    return any(word in cv_terms for word in key.split())


def _print_keyword_report(
    job_analysis, cv_data: dict, gap_list: list, console
) -> None:
    """Report keyword coverage: matched, CV-supported but missing from ad,
    and unsupported gaps. Never adds unsupported keywords."""
    cv_terms = _cv_terms(cv_data)
    job_keywords = [k for k in job_analysis.keywords if k]

    supported: list[str] = []
    unsupported: list[str] = []
    for kw in job_keywords:
        if _keyword_supported(kw, cv_terms):
            supported.append(kw)
        else:
            unsupported.append(kw)

    # CV skills that the ad does not ask for (supported by JSON, missing from ad).
    cv_skills: list[str] = []
    for cat_items in cv_data.get("technical_skills", {}).values():
        cv_skills.extend(cat_items)
    cv_skills = sorted({s for s in cv_skills if s})
    ad_keyword_terms = set()
    for kw in job_keywords:
        ad_keyword_terms.update(kw.lower().split())
    cv_supported_missing = [
        s for s in cv_skills if s.lower() not in ad_keyword_terms
    ]

    console.print("[bold]Keyword report[/bold]")
    console.print(
        f"  Job ad keywords: {len(job_keywords)}  "
        f"supported by CV: {len(supported)}  "
        f"unsupported gaps: {len(unsupported)}"
    )
    if supported:
        console.print("  [green]Supported by CV:[/green] " + ", ".join(supported))
    if unsupported:
        console.print("  [red]Unsupported gaps (not in CV):[/red] "
                      + ", ".join(unsupported))
    if cv_supported_missing:
        console.print(
            "  [dim]CV-supported but not asked for by ad:[/dim] "
            + ", ".join(cv_supported_missing)
        )


def _check_docx_contents(docx_path: Path, cv_data: dict, name: str) -> list[str]:
    """Check that every role, education entry, skill category, Professional Summary,
    and Skills item is in the DOCX.

    Returns list of missing items (empty = all present).
    """
    from docx import Document

    doc = Document(str(docx_path))
    all_text = "\n".join(p.text for p in doc.paragraphs)

    missing: list[str] = []

    # Check every employer
    for exp in cv_data.get("professional_experience", []):
        employer = exp.get("employer", "")
        if employer and employer not in all_text:
            missing.append(f"employer: {employer}")

    # Check every education qualification
    for edu in cv_data.get("education", []):
        qual = edu.get("qualification", "")
        if qual and qual not in all_text:
            missing.append(f"education: {qual}")

    # Check every skill category heading
    tech_skills = cv_data.get("technical_skills", {})
    for cat_key in tech_skills:
        heading = SKILL_CATEGORY_LABELS.get(cat_key, cat_key)
        if heading not in all_text:
            missing.append(f"skill category: {heading}")

    # Check Professional Summary section exists (if CV has profile data)
    if cv_data.get("professional_profile", {}).get("experience_summary") and "Professional Summary" not in all_text:
        missing.append("section: Professional Summary")

    # Check Technical Skills section exists (if CV has technical skills)
    if cv_data.get("technical_skills") and "Technical Skills" not in all_text:
        missing.append("section: Technical Skills")

    # Check Professional Experience section exists (if CV has experience)
    if cv_data.get("professional_experience") and "Professional Experience" not in all_text:
        missing.append("section: Professional Experience")

    # Check Education section exists (if CV has education)
    if cv_data.get("education") and "Education" not in all_text:
        missing.append("section: Education")

    return missing


def run_flow(job_file: str, verbose: bool = False, generate_pdf: bool = False, skip_ats: bool = False) -> int:
    logger, progress_logger_filters = setup_logging(verbose=verbose)
    progress = PipelineProgress(logger=logger)
    name = job_name_from_path(job_file)

    matched = 0
    gaps = 0
    ats_bullets = []

    try:
        cv_data = load_cv()
        job_text = Path(job_file).read_text(encoding="utf-8")

        # Redact only exact personal_information values in log output.
        pi = cv_data.get("personal_information", {})
        for f in progress_logger_filters:
            f.set_pii_values(pi)

        # --- Step 1: Analyse ---
        progress.start_step("analyse", "Analyse job ad")
        from cv_tailor.analyse import build_prompt
        client = get_client()
        analysis = parse_json_response(
            client=client,
            messages=[{"role": "user", "content": build_prompt(job_text)}],
            schema=JobAnalysis,
            step="analyse",
        )
        analysis.source_file = Path(job_file).name
        matched = (
            len(analysis.must_have_skills)
            + len(analysis.nice_to_have_skills)
            + len(analysis.keywords)
        )
        progress.finish_step(
            "analyse", success=True, message=f"{matched} requirements extracted"
        )

        # --- Step 2: Match (existing pipeline) ---
        progress.start_step("match", "Match requirements to CV evidence")
        job_analysis, plan = match_job(name)
        save_match(name, job_analysis, plan)
        cv_skills = set()
        for cat_items in cv_data.get("technical_skills", {}).values():
            cv_skills.update(s.lower() for s in cat_items)
        gap_list = []
        for req in job_analysis.must_have_skills:
            if req.lower() not in cv_skills:
                gap_list.append(req)
        for req in job_analysis.nice_to_have_skills:
            if req.lower() not in cv_skills:
                gap_list.append(req)
        gaps = len(gap_list)
        matched = len(job_analysis.must_have_skills) + len(job_analysis.nice_to_have_skills) + len(job_analysis.keywords)
        match_result = MatchResult(job_analysis=job_analysis, plan=plan, gaps=[
            Gap(requirement=g, reason="No matching evidence found in CV.") for g in gap_list
        ])
        progress.finish_step(
            "match", success=True, message=f"{matched} matched, {gaps} gaps"
        )

        # --- Step 3: Write (initial draft) ---
        progress.start_step("write", "Draft tailored CV")
        draft = write_initial_draft(match_result, cv_data)
        gaps = len(match_result.gaps)
        save_draft(draft, name)
        progress.finish_step(
            "write",
            success=True,
            message=f"{len(draft.skills)} skill categories, {len(draft.experience)} roles",
        )

        # --- Step 4: ATS Keyword Extraction & Matching ---
        if not skip_ats:
            progress.start_step("ats_keywords", "Extract & match job keywords for ATS")
            job_keywords = extract_keywords(job_text)
            ats_match_result = match_keywords(job_keywords, cv_data)
            progress.finish_step(
                "ats_keywords",
                success=True,
                message=f"ATS match: {ats_match_result.match_score:.1f}% ({ats_match_result.matched_count}/{ats_match_result.total_count})"
            )

            # --- Step 5: ATS Rewrite ---
            progress.start_step("ats_rewrite", "Rewrite CV content with job keywords")
            draft, ats_bullets = apply_ats_optimization(draft, job_analysis, ats_match_result, cv_data)
            save_draft(draft, name)
            progress.finish_step(
                "ats_rewrite",
                success=True,
                message=f"Optimized {len(ats_bullets)} bullets, summary, skills"
            )
        else:
            # Create minimal match result for reporting
            from cv_tailor.schemas import JobDescriptionKeywords
            job_keywords = JobDescriptionKeywords()
            ats_match_result = ATSMatchResult(
                job_keywords=job_keywords,
                keyword_matches=[],
                matched_keywords=[],
                missing_keywords=[],
                match_score=0.0,
                matched_count=0,
                total_count=0,
            )

        # --- Step 6: Review ---
        progress.start_step("review", "Review and refine draft", total=3)
        cv = load_cv()
        draft, model_reviewed = review_draft(cv, draft)
        save_draft(draft, name)

        if model_reviewed:
            progress.finish_step(
                "review",
                success=True,
                message="review completed; high-severity issues reverted to source",
            )
        else:
            progress.finish_step(
                "review",
                success=False,
                message="model review unavailable; original bullets kept",
            )

        # --- Step 7: Render ---
        progress.start_step("render", "Render CV to .docx")
        docx_path = Path("output") / f"{name}.docx"
        render(draft, str(docx_path))
        progress.finish_step("render", success=True, message=f"DOCX: {docx_path.name}")

        # --- Step 8: PDF Generation (optional) ---
        pdf_path = None
        if generate_pdf:
            progress.start_step("pdf", "Convert to text-based PDF")
            try:
                pdf_path = render_to_pdf(str(docx_path))
                progress.finish_step("pdf", success=True, message=f"PDF: {Path(pdf_path).name}")
            except Exception as e:
                progress.finish_step("pdf", success=False, message=f"PDF failed: {e}")
                logger.warning("PDF generation failed: %s", e)

        # --- Checks: verify all content present ---
        missing = _check_docx_contents(docx_path, cv_data, name)
        if missing:
            progress.stop()
            for m in missing:
                logger.error("Missing from DOCX: %s", m)
            progress.console.print(
                f"[red]✗ CHECK FAILED: {len(missing)} item(s) missing from DOCX[/red]"
            )
            for m in missing:
                progress.console.print(f"  [red]- {m}[/red]")
            return 1

        # --- Step 9: ATS Validation ---
        progress.start_step("validate", "Validate CV against ATS requirements")
        validation = validate_cv_ats(
            str(docx_path),
            job_file,
            job_text=job_text,
            cv_data=cv_data,
        )
        progress.finish_step(
            "validate",
            success=validation.passed,
            message=f"ATS: {'PASS' if validation.passed else 'FAIL'} - {validation.keyword_coverage_score:.1f}% keyword coverage"
        )

        # --- Gap report ---
        gap_path = Path("output") / f"{name}.gap_report.txt"
        lines = [
            f"Gap report for {name}",
            f"Source: {job_file}",
            f"Unmatched requirements: {len(gap_list)}",
            "",
        ]
        for g in gap_list:
            lines.append(f"- {g}: No matching evidence found in CV.")
        if not skip_ats and ats_match_result.missing_keywords:
            lines.append("")
            lines.append("ATS Missing Keywords:")
            for kw in ats_match_result.missing_keywords[:20]:
                lines.append(f"  - {kw}")
        gap_path.write_text("\n".join(lines), encoding="utf-8")

        # --- ATS Report ---
        ats_report = generate_ats_report(
            str(docx_path),
            job_file,
            cv_data,
            ats_match_result,
            ats_bullets,
        )
        report_path = Path("output") / f"{name}.ats_report.json"
        report_path.write_text(json.dumps(ats_report, indent=2), encoding="utf-8")

        # --- Keyword report ---
        _print_keyword_report(job_analysis, cv_data, gap_list, progress.console)

        # --- Removed/reverted report ---
        removed_path = Path("output") / f"{name}.removed.txt"
        reverted_lines = [
            f"Reverted bullets for {name}",
            f"Count: {0}",
            "",
            "No bullets were deleted. Some may have been reverted to original "
            "CV wording if they failed review.",
        ]
        removed_path.write_text("\n".join(reverted_lines), encoding="utf-8")

        # --- Summary ---
        progress.stop()
        output_files = f"{docx_path.name}"
        if pdf_path:
            output_files += f", {Path(pdf_path).name}"
        output_files += f", {report_path.name}"

        progress.show_summary(
            matched=matched,
            gaps=gaps,
            removed=0,
            output_path=output_files,
        )

        # Print ATS summary
        progress.console.print()
        progress.console.print("[bold]ATS Report Summary[/bold]")
        progress.console.print(f"  Keyword Coverage: {validation.keyword_coverage_score:.1f}%")
        progress.console.print(f"  Matched Keywords: {ats_match_result.matched_count}/{ats_match_result.total_count}")
        progress.console.print(f"  Missing Keywords: {len(ats_match_result.missing_keywords)}")
        progress.console.print(f"  ATS Validation: {'[green]PASS[/green]' if validation.passed else '[red]FAIL[/red]'}")
        if validation.warnings:
            progress.console.print("  [yellow]Warnings:[/yellow]")
            for w in validation.warnings:
                progress.console.print(f"    - {w}")
        progress.console.print(f"  Full report: {report_path}")

        return 0

    except Exception as exc:
        progress.stop()
        tb = traceback.format_exc()
        logger.error("Pipeline failed: %s", exc)
        logger.debug("Traceback:\n%s", tb)
        progress.console.print(f"[red]✗ Pipeline failed:[/red] {exc}")
        progress.console.print(f"[dim]Full traceback written to {LOG_DIR}[/dim]")
        return 1


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Tailor a CV to a job advertisement (ATS-friendly).")
    parser.add_argument("job_file", help="Path to job ad file, e.g. jobs/example.txt")
    parser.add_argument(
        "--verbose", action="store_true", help="Show DEBUG-level console output"
    )
    parser.add_argument(
        "--pdf", action="store_true", help="Also generate text-based PDF (requires LibreOffice)"
    )
    parser.add_argument(
        "--skip-ats", action="store_true", help="Skip ATS keyword extraction and rewrite (faster)"
    )
    args = parser.parse_args(argv)

    return run_flow(args.job_file, verbose=args.verbose, generate_pdf=args.pdf, skip_ats=args.skip_ats)


if __name__ == "__main__":
    raise SystemExit(main())
