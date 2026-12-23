"""Add relatable 'Simple Explanation' + 'Real-World Use Case' callouts to every topic in the notes repo.

Idempotent: skips any topic that already contains 'Simple Explanation:'.
Uses structured JSON output via google-genai (automatic fallback on 503 spikes).

Usage:
  python add_simple_explanations.py --dry-run --file core-java/01_Java_Basics_Foundations.md
  python add_simple_explanations.py --file core-java/01_Java_Basics_Foundations.md
  python add_simple_explanations.py --all
"""

from __future__ import annotations

import argparse
import os
import re
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path
from typing import Any

from dotenv import load_dotenv
from google import genai
from pydantic import BaseModel, Field

from topic_picker import resolve_notes_dir

PROJECT_ROOT = Path(__file__).resolve().parent
EXCLUDED_NAMES = {"README.md", "00_Study_Roadmap.md"}
SKIP_DIRS = {".git", ".idea", ".vscode", ".venv", "venv", "node_modules"}

MARKER = "💡 Simple Explanation:"

# Match Qn., Problem n:, Incident n:, or numbered ### sections
HEADING_PATTERNS = [
    re.compile(r"(?m)^(###\s+Q\d+[.:]?\s+.+)$"),
    re.compile(r"(?m)^(###\s+Problem\s+\d+:\s*.+)$"),
    re.compile(r"(?m)^(##\s+Incident\s+\d+:\s*.+)$"),
    re.compile(r"(?m)^(###\s+\d+\.\s+.+)$"),
]

FALLBACK_MODELS = ("gemini-3.5-flash-lite", "gemini-3.1-flash-lite", "gemini-4-hydrogen")


class TopicExplanation(BaseModel):
    heading_key: str = Field(description="Exact heading text copied from the prompt input.")
    simple_explanation: str = Field(
        description=(
            "1-2 super easy, beginner-friendly sentences using a relatable everyday analogy "
            "(e.g., kitchen, library, traffic, bank teller, coffee shop). No jargon without plain words."
        )
    )
    real_world_use_case: str = Field(
        description=(
            "1-2 crisp sentences showing a concrete real-world scenario (e.g., UPI payments, "
            "Swiggy/Zomato order tracking, Netflix streaming, Amazon flash sale, banking apps, Git, Slack)."
        )
    )


class FileExplanations(BaseModel):
    items: list[TopicExplanation]


def _get_client() -> tuple[genai.Client, list[str]]:
    load_dotenv(PROJECT_ROOT / ".env", override=False)
    api_key = os.getenv("GEMINI_API_KEY")
    if not api_key:
        raise EnvironmentError("GEMINI_API_KEY is not set in .env.")
    # Prefer gemini-3.5-flash-lite for fast, reliable bulk enrichment without 503 delays
    env_model = os.getenv("ENRICH_MODEL", "gemini-3.5-flash-lite")
    chain: list[str] = []
    for m in (env_model, *FALLBACK_MODELS):
        if m not in chain:
            chain.append(m)
    client = genai.Client(
        api_key=api_key,
        http_options={"timeout": 90_000, "retry_options": {"attempts": 1}},
    )
    return client, chain


def _extract_sections(text: str) -> list[dict[str, Any]]:
    """Find topic sections in a markdown file preserving exact character spans."""
    matches: list[re.Match[str]] = []
    for pat in HEADING_PATTERNS:
        found = list(pat.finditer(text))
        if found:
            matches = found
            break
    if not matches:
        return []

    sections: list[dict[str, Any]] = []
    for idx, m in enumerate(matches):
        heading = m.group(1).strip()
        heading_clean = re.sub(r"^#+\s+", "", heading).strip()
        start = m.end()
        end = matches[idx + 1].start() if idx + 1 < len(matches) else len(text)
        body = text[start:end]

        # Avoid swallowing a subsequent `## ` section or trailing `---`
        next_h2 = re.search(r"(?m)^##\s+", body)
        if next_h2 and not heading.startswith("## "):
            body_slice = body[: next_h2.start()]
            insert_at = start + next_h2.start()
        else:
            body_slice = body
            insert_at = end

        # Trim trailing separator `---` so callout inserts cleanly ABOVE the divider
        hr_match = re.search(r"\n---\s*$", body_slice)
        if hr_match:
            insert_at = start + hr_match.start()
            body_slice = body_slice[: hr_match.start()]

        # Also skip footer navigation links (`> **Next Chapter**: ...`)
        nav_match = re.search(r"\n>\s*\*\*Next Chapter\*\*:", body_slice)
        if nav_match:
            insert_at = start + nav_match.start()
            body_slice = body_slice[: nav_match.start()]

        if len(body_slice.strip()) < 60:
            continue
        if MARKER in body_slice:
            continue

        # Trim trailing whitespace before inserting
        while insert_at > start and text[insert_at - 1] in ("\n", "\r", " ", "\t"):
            insert_at -= 1

        sections.append(
            {
                "heading_key": heading_clean,
                "excerpt": body_slice.strip()[:900],
                "insert_at": insert_at,
            }
        )
    return sections


def _generate_for_batch(
    client: genai.Client,
    models: list[str],
    rel_name: str,
    batch: list[dict[str, Any]],
) -> dict[str, TopicExplanation]:
    blocks = []
    for item in batch:
        blocks.append(f"HEADING: {item['heading_key']}\nNOTES:\n{item['excerpt']}")
    joined = "\n\n---\n\n".join(blocks)

    prompt = f"""You are making senior Java / Spring / Backend / AI interview notes super easy and relatable to read.
Source file: `{rel_name}`

For EACH heading below, write:
1. `simple_explanation`: 1-2 VERY easy, plain-English sentences using an everyday real-life analogy (like a restaurant, library, traffic light, coffee shop, ATM queue, post office, hotel check-in, etc.). Anyone reading it should instantly "get it!"
2. `real_world_use_case`: 1-2 concrete sentences naming a relatable real-world system/app scenario (like UPI payments, Swiggy/Zomato, Amazon flash sales, Netflix, Uber, banking apps, GitHub, Slack).

Rules:
- Copy `heading_key` EXACTLY as given.
- Keep it short, crisp, warm, and jargon-light. Do NOT use markdown bold/headers/backticks inside values unless strictly needed for a single keyword.
- Return exactly {len(batch)} items.

{joined}
"""
    schema = FileExplanations.model_json_schema()
    last_err: Exception | None = None
    for model in models:
        for attempt in range(1, 3):
            try:
                resp = client.interactions.create(
                    model=model,
                    input=prompt,
                    response_format={
                        "type": "text",
                        "mime_type": "application/json",
                        "schema": schema,
                    },
                )
                if not resp.output_text:
                    raise ValueError("Empty response")
                parsed = FileExplanations.model_validate_json(resp.output_text)
                return {it.heading_key.strip(): it for it in parsed.items}
            except Exception as exc:
                last_err = exc
                msg = str(exc).lower()
                if "503" in msg or "service_unavailable" in msg or "high demand" in msg:
                    break
                if attempt < 2:
                    time.sleep(1.5 * attempt)
    raise RuntimeError(f"Failed enriching {rel_name}: {last_err}")


def _clean_line(text: str) -> str:
    return re.sub(r"\s+", " ", text.replace("\n", " ")).strip()


def process_file(
    notes_dir: Path,
    file_path: Path,
    client: genai.Client,
    models: list[str],
    dry_run: bool = False,
    batch_size: int = 6,
) -> tuple[str, int]:
    rel = file_path.relative_to(notes_dir).as_posix()
    text = file_path.read_text(encoding="utf-8")
    sections = _extract_sections(text)
    if not sections:
        return rel, 0

    explanations: dict[str, TopicExplanation] = {}
    for i in range(0, len(sections), batch_size):
        batch = sections[i : i + batch_size]
        res = _generate_for_batch(client, models, rel, batch)
        explanations.update(res)

    # Insert from bottom to top so earlier character offsets remain valid
    updated = text
    applied = 0
    for sec in sorted(sections, key=lambda s: s["insert_at"], reverse=True):
        key = sec["heading_key"]
        item = explanations.get(key)
        if not item:
            # Fuzzy fallback match by prefix
            for k, v in explanations.items():
                if k.lower().startswith(key[:18].lower()) or key.lower().startswith(k[:18].lower()):
                    item = v
                    break
        if not item:
            continue

        simple = _clean_line(item.simple_explanation)
        usecase = _clean_line(item.real_world_use_case)
        callout = (
            f"\n\n> **{MARKER}** {simple}\n"
            f">\n"
            f"> **🌍 Real-World Use Case:** {usecase}"
        )
        pos = sec["insert_at"]
        updated = updated[:pos] + callout + updated[pos:]
        applied += 1

    if dry_run:
        print(f"[DRY-RUN] {rel}: would add {applied}/{len(sections)} simple explanations")
        if applied and sections:
            sample = explanations.get(sections[0]["heading_key"]) or next(iter(explanations.values()))
            print(f"  Sample heading: {sections[0]['heading_key']}")
            print(f"  Simple:         {sample.simple_explanation}")
            print(f"  Use case:       {sample.real_world_use_case}")
    elif applied > 0:
        file_path.write_text(updated, encoding="utf-8")
        print(f"[UPDATED] {rel}: +{applied}/{len(sections)} explanations")
    return rel, applied


def main() -> None:
    parser = argparse.ArgumentParser(description="Add Simple Explanation + Real-World Use Case to all topics.")
    parser.add_argument("--notes-dir", default=None)
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--file", help="Relative path to one markdown file inside notes repo.")
    group.add_argument("--all", action="store_true", help="Enrich all markdown files across all folders.")
    parser.add_argument("--dry-run", action="store_true", help="Preview without editing files.")
    parser.add_argument("--workers", type=int, default=4, help="Parallel file workers (default: 4).")
    args = parser.parse_args()

    notes_dir = resolve_notes_dir(args.notes_dir)
    client, models = _get_client()

    if args.file:
        target = notes_dir / args.file
        if not target.exists():
            raise FileNotFoundError(f"Not found: {target}")
        process_file(notes_dir, target, client, models, dry_run=args.dry_run)
        return

    all_files = sorted(
        p
        for p in notes_dir.rglob("*.md")
        if p.name not in EXCLUDED_NAMES and not any(part in SKIP_DIRS for part in p.relative_to(notes_dir).parts)
    )
    total_added = 0
    failed: list[tuple[str, str]] = []
    with ThreadPoolExecutor(max_workers=max(1, args.workers)) as pool:
        futs = {
            pool.submit(process_file, notes_dir, fp, client, models, args.dry_run): fp
            for fp in all_files
        }
        for fut in as_completed(futs):
            fp = futs[fut]
            rel = fp.relative_to(notes_dir).as_posix()
            try:
                _, added = fut.result()
                total_added += added
            except Exception as exc:
                failed.append((rel, str(exc)))
                print(f"[FAILED]  {rel}: {exc}")

    print(f"\nDone! Total topics enriched: {total_added} | Failed files: {len(failed)}")
    if failed:
        for rel, err in failed:
            print(f"  - {rel}: {err[:180]}")


if __name__ == "__main__":
    main()
