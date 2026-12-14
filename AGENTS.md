# CV Tailor CLI — Agent Guidelines

## Purpose
A Python CLI that tailors a professional CV to a job advertisement. It reads a source-of-truth CV and a job ad, then produces a tailored CV without inventing any facts.

## Source of Truth (read-only)
- `venkata_narendra_cv_source_of_truth.json` is the **only** source of factual CV content.
- Treat this file as **read-only**. Never modify it.
- Never invent skills, employers, dates, or numbers. If the source JSON does not contain a fact, the CLI must not fabricate it. Prefer omitting or marking as unavailable rather than hallucinating.
- Inspect the JSON **keys and structure only** during development. Do not print or log CV values (names, employers, dates, numbers, skills, etc.).

## Environment
- Python virtual environment: `venv/`
- Dependencies: `requirements.txt` (install into the venv)
- **No agent frameworks** (no LangChain, AutoGen, CrewAI, etc.). Plain Python stdlib + light third-party libs only.

## Directories (git-ignored)
- `.env` — secrets. Never open, print, or commit `.env`.
- `venkata_narendra_cv_source_of_truth.json` — source of truth; not committed.
- `jobs/` — incoming job ads (input).
- `output/` — generated tailored CVs.

## Conventions
- Keep logic in Python modules under the project root or a `src/` package.
- CLI entry point: a console script invoked via `python -m cv_tailor` or `python cv_tailor/cli.py`.
- Validate job-ad input before tailoring.
- All output written to `output/`; never to the repo root.
