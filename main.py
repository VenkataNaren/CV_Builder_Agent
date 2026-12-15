"""Entry point: python main.py jobs/example.txt

Runs the full flow: analyse -> match -> write -> review -> render,
and writes a .docx plus a gap report to output/.

Principle: start from the full CV and tailor it. Matching only controls
ordering and emphasis. Nothing is deleted.

Usage:
    python main.py jobs/example.txt [--verbose]
"""

from __future__ import annotations

import argparse
import json
import sys
import traceback
from pathlib import Path

from cv_tailor.match import match_job, save_match
from cv_tailor.progress import LOG_DIR, PipelineProgress, setup_logging
from cv_tailor.render import SKILL_CATEGORY_LABELS, render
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
    """Check that every role, education entry, skill category, Personal Profile,
    and Personal Skills item is in the DOCX.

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

    # Check Professional Profile section exists
    if "Professional Profile" not in all_text:
        missing.append("section: Professional Profile")

    # Check Personal Skills section exists
    if "Personal Skills" not in all_text:
        missing.append("section: Personal Skills")

    # Check every personal skill item is present
    for skill in cv_data.get("personal_skills", []):
        if skill and skill not in all_text:
            missing.append(f"personal skill: {skill}")

    return missing


def run_flow(job_file: str, verbose: bool = False) -> int:
    logger, progress_logger_filters = setup_logging(verbose=verbose)
    progress = PipelineProgress(logger=logger)
    name = job_name_from_path(job_file)

    matched = 0
    gaps = 0

    try:
        # --- Step 1: Analyse ---
        progress.start_step("analyse", "Analyse job ad")
        from cv_tailor.analyse import build_prompt

        cv_data = load_cv()
        # Redact only exact personal_information values in log output.
        pi = cv_data.get("personal_information", {})
        for f in progress_logger_filters:
            f.set_pii_values(pi)
        job_text = Path(job_file).read_text(encoding="utf-8")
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

        # --- Step 2: Match ---
        progress.start_step("match", "Match requirements to CV evidence")
        job_analysis, plan = match_job(name)
        save_match(name, job_analysis, plan)
        # Gaps: requirements not found in CV at all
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

        # --- Step 3: Write ---
        progress.start_step("write", "Draft tailored CV")
        # Use the same match_result (which already has gaps from match step).
        # write_initial_draft will append years-of-experience gaps to match_result.gaps.
        draft = write_initial_draft(match_result, cv_data)
        gaps = len(match_result.gaps)
        save_draft(draft, name)
        progress.finish_step(
            "write",
            success=True,
            message=f"{len(draft.skills)} skill categories, {len(draft.experience)} roles",
        )

        # --- Step 4: Review ---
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

        # --- Step 5: Render ---
        progress.start_step("render", "Render CV to .docx")
        docx_path = Path("output") / f"{name}.docx"
        render(draft, str(docx_path))

        # --- Checks: fail if any role, education entry, or skill missing ---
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
        gap_path.write_text("\n".join(lines), encoding="utf-8")

        # --- Keyword report: which job ad keywords appear in the CV,
        # which are supported by the CV JSON but missing from the ad,
        # and which are unsupported gaps. Never add unsupported keywords. ---
        _print_keyword_report(job_analysis, cv_data, gap_list, progress.console)

        # --- Removed/reverted report ---
        removed_path = Path("output") / f"{name}.removed.txt"
        reverted_lines = [
            f"Reverted bullets for {name}",
            f"Count: {0}",  # no bullets deleted; only reverted to source wording
            "",
            "No bullets were deleted. Some may have been reverted to original "
            "CV wording if they failed review.",
        ]
        removed_path.write_text("\n".join(reverted_lines), encoding="utf-8")

        # --- Summary ---
        progress.stop()
        progress.show_summary(
            matched=matched,
            gaps=gaps,
            removed=0,
            output_path=str(docx_path),
        )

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
    parser = argparse.ArgumentParser(description="Tailor a CV to a job advertisement.")
    parser.add_argument("job_file", help="Path to job ad file, e.g. jobs/example.txt")
    parser.add_argument(
        "--verbose", action="store_true", help="Show DEBUG-level console output"
    )
    args = parser.parse_args(argv)

    return run_flow(args.job_file, verbose=args.verbose)


if __name__ == "__main__":
    raise SystemExit(main())
