"""Review a TailoredCV against its source evidence.

This module provides a standalone review pipeline (alternative to the main
pipeline's verify.review_draft). Uses :mod:`cv_tailor.verify` for plain-code
fact checking and model-based exaggeration/weak-wording detection.
Coordinates up to 3 review rounds.

Usage:
    python -m cv_tailor.review <job_name>

Reads ``output/<job_name>.draft.json`` and writes
``output/<job_name>.review.json`` plus a revised
``output/<job_name>.draft.json`` when issues are fixed.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any

from cv_tailor.schemas import ReviewIssue, ReviewResult, TailoredCV
from cv_tailor.verify import review_with_model, review_bullets
from cv_tailor.write import save_draft
from llm import LLMError

CV_PATH = Path("venkata_narendra_cv_source_of_truth.json")
OUTPUT_DIR = Path("output")

MAX_ROUNDS = 3


def load_cv() -> dict[str, Any]:
    """Load the read-only source-of-truth CV."""
    with open(CV_PATH, "r", encoding="utf-8") as f:
        return json.load(f)


def review_draft(name: str) -> tuple[ReviewResult, TailoredCV]:
    """Run one review round on the draft for <job_name>."""
    draft_path = OUTPUT_DIR / f"{name}.draft.json"
    if not draft_path.is_file():
        raise FileNotFoundError(f"Draft not found: {draft_path.resolve()}")

    draft = TailoredCV.model_validate_json(draft_path.read_text(encoding="utf-8"))
    cv = load_cv()

    # Round number: count existing review files to infer the round.
    existing = sorted(OUTPUT_DIR.glob(f"{name}.review.*.json"))
    round_num = len(existing) + 1

    # Collect all bullets from all roles for review
    all_bullets: list[tuple[str, list]] = []  # (role_source_id, bullets)
    for role in draft.experience:
        role_source_id = f"professional_experience[{draft.experience.index(role)}]"
        all_bullets.append((role_source_id, role.bullets))

    all_issues: list[ReviewIssue] = []

    for role_source_id, bullets in all_bullets:
        # Code-based fact checking
        fact_issues, _ = review_bullets(cv, bullets)
        # Model-based review
        model_issues = review_with_model(cv, bullets)
        all_issues.extend(fact_issues)
        all_issues.extend(model_issues)

    items_to_remove: list[str] = []
    items_to_rewrite: list[str] = []

    for issue in all_issues:
        if issue.severity == "high":
            if issue.source_id not in items_to_remove:
                items_to_remove.append(issue.source_id)
        elif issue.source_id not in items_to_rewrite:
            items_to_rewrite.append(issue.source_id)

    result = ReviewResult(
        issues=all_issues,
        source_ids_to_revert=items_to_remove,
        pass_=len([i for i in all_issues if i.severity == "high"]) == 0,
    )

    # Persist review result.
    review_path = OUTPUT_DIR / f"{name}.review.{round_num}.json"
    review_path.write_text(result.model_dump_json(indent=2), encoding="utf-8")

    return result, draft


def save_review_summary(result: ReviewResult, name: str) -> Path:
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    path = OUTPUT_DIR / f"{name}.review.json"
    path.write_text(result.model_dump_json(indent=2), encoding="utf-8")
    return path


def main(argv: list[str] | None = None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    if len(argv) != 1:
        print("Usage: python -m cv_tailor.review <job_name>")
        print("  Reviews output/<job_name>.draft.json (single round); writes review result")
        return 1

    name = argv[0]
    try:
        result, draft = review_draft(name)
        save_review_summary(result, name)
    except (FileNotFoundError, LLMError) as exc:
        print(f"ERROR: {exc}")
        return 1

    print(f"\nReview complete: {len(result.issues)} issues, "
          f"{len(result.source_ids_to_revert)} to revert, pass={result.pass_}")
    if not result.pass_:
        print("High-severity issues found. Re-run after fixing or use main pipeline.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
