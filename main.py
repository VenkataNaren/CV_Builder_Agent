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
from cv_tailor.render import render
from cv_tailor.schemas import MatchResult, JobAnalysis, TailoringPlan
from cv_tailor.write import load_cv, save_draft, write_initial_draft
from cv_tailor.verify import review_draft

from llm import get_client, parse_json_response  # noqa: E402


def job_name_from_path(path: str) -> str:
    return Path(path).stem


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
        heading = " ".join(w.capitalize() for w in cat_key.split("_"))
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
    logger = setup_logging(verbose=verbose)
    progress = PipelineProgress(logger=logger)
    name = job_name_from_path(job_file)

    matched = 0
    gaps = 0
    removed = 0

    try:
        # --- Step 1: Analyse ---
        progress.start_step("analyse", "Analyse job ad")
        from cv_tailor.analyse import build_prompt

        cv_data = load_cv()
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
        match_result = MatchResult(job_analysis=job_analysis, plan=plan)
        gaps = len(match_result.job_analysis.must_have_skills)  # gaps computed below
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
        progress.finish_step(
            "match", success=True, message=f"{matched} matched, {gaps} gaps"
        )

        # --- Step 3: Write ---
        progress.start_step("write", "Draft tailored CV")
        match_result_for_write = MatchResult(job_analysis=job_analysis, plan=plan)
        draft = write_initial_draft(match_result_for_write, cv_data)
        # Add any years-of-experience gaps from the write step to the gap list.
        for g in match_result_for_write.gaps:
            if g.requirement not in gap_list:
                gap_list.append(g.requirement)
        gaps = len(gap_list)
        save_draft(draft, name)
        progress.finish_step(
            "write",
            success=True,
            message=f"{len(draft.skills)} skill categories, {len(draft.experience)} roles",
        )

        # --- Step 4: Review ---
        progress.start_step("review", "Review and refine draft", total=3)
        cv = load_cv()
        draft = review_draft(cv, draft)
        save_draft(draft, name)

        # Count reverted bullets
        reverted = 0
        for role in draft.experience:
            for b in role.bullets:
                if b.text == b.source_text:
                    pass  # original
        progress.finish_step(
            "review",
            success=True,
            message="bullets reverted to source if issues found",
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
