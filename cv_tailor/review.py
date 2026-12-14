"""Review a DraftCV against its source evidence.

Uses :mod:`cv_tailor.verify` for plain-code fact checking and model-based
exaggeration/weak-wording detection. Coordinates up to 3 review rounds.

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

from cv_tailor.schemas import DraftCV, ReviewIssue, ReviewResult, RevisionRequest
from cv_tailor.verify import review_with_model, verify_facts
from cv_tailor.write import revise_draft, save_draft
from llm import LLMError

CV_PATH = Path("venkata_narendra_cv_source_of_truth.json")
OUTPUT_DIR = Path("output")

MAX_ROUNDS = 3


def load_cv() -> dict[str, Any]:
    """Load the read-only source-of-truth CV."""
    with open(CV_PATH, "r", encoding="utf-8") as f:
        return json.load(f)


def review_draft(name: str) -> tuple[ReviewResult, DraftCV]:
    """Run one review round on the draft for <job_name>."""
    draft_path = OUTPUT_DIR / f"{name}.draft.json"
    if not draft_path.is_file():
        raise FileNotFoundError(f"Draft not found: {draft_path.resolve()}")

    draft = DraftCV.model_validate_json(draft_path.read_text(encoding="utf-8"))
    cv = load_cv()

    # Round number: count existing review files to infer the round.
    existing = sorted(OUTPUT_DIR.glob(f"{name}.review.*.json"))
    round_num = len(existing) + 1

    fact_issues = verify_facts(draft, cv)
    model_issues = review_with_model(draft, cv)

    all_issues = fact_issues + model_issues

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
        items_to_remove=items_to_remove,
        items_to_rewrite=items_to_rewrite,
        round=round_num,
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


def run_pipeline(name: str) -> tuple[DraftCV, list[ReviewResult]]:
    """Run the write -> review -> revise loop for up to ``MAX_ROUNDS`` rounds.

    Returns the final (possibly revised) draft and all review results.
    If anything is still unsupported after ``MAX_ROUNDS``, it is removed
    and reported.
    """
    draft_path = OUTPUT_DIR / f"{name}.draft.json"
    if not draft_path.is_file():
        raise FileNotFoundError(f"Draft not found: {draft_path.resolve()}")

    cv = load_cv()
    draft = DraftCV.model_validate_json(draft_path.read_text(encoding="utf-8"))
    results: list[ReviewResult] = []

    for round_num in range(1, MAX_ROUNDS + 1):
        result, _ = review_draft(name)
        results.append(result)

        print(f"Round {result.round}: {len(result.issues)} issues, "
              f"{len(result.items_to_remove)} to remove, "
              f"{len(result.items_to_rewrite)} to rewrite, pass={result.pass_}")

        if result.pass_:
            break

        if round_num < MAX_ROUNDS:
            # Revise and loop again.
            draft = revise_draft(draft, result, cv)
            save_draft(draft, name)
        else:
            # Final round: remove anything still flagged high-severity.
            remove_ids = set(result.items_to_remove)
            draft.skills = [i for i in draft.skills if i.source_id not in remove_ids]
            draft.experience = [i for i in draft.experience if i.source_id not in remove_ids]
            if any(i.severity == "high" and i.source_id == "" for i in result.issues):
                draft.summary = ""
            save_draft(draft, name)
            print(f"MAX_ROUNDS reached. Removed {len(remove_ids)} unsupported items.")

    save_review_summary(results[-1], name)
    return draft, results


def main(argv: list[str] | None = None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    if len(argv) != 1:
        print("Usage: python -m cv_tailor.review <job_name>")
        print("  Reviews output/<job_name>.draft.json (up to 3 rounds); writes review + revised draft")
        return 1

    name = argv[0]
    try:
        draft, results = run_pipeline(name)
    except (FileNotFoundError, LLMError) as exc:
        print(f"ERROR: {exc}")
        return 1

    final = results[-1]
    print(f"\nFinal: {len(draft.skills)} skills, {len(draft.experience)} experience bullets, "
          f"{len(final.issues)} issues, pass={final.pass_}")
    if not final.pass_:
        print("Unsupported items were removed after", MAX_ROUNDS, "rounds.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
