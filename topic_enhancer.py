"""Audit and enhance the Java interview preparation notes repository with new & trending topics.

Usage examples:
  # 1. Audit all modules (find thin modules and topics missing code examples)
  python topic_enhancer.py --audit

  # 2. Preview trending Java 25-27 / Spring AI 2.0 / MCP Q&A additions (dry-run by default)
  python topic_enhancer.py --suggest-trending --topic "Java 25 LTS, Spring Boot 4, Spring AI 2.0 & MCP"

  # 3. Append generated trending module directly into notes repo (after reviewing!)
  python topic_enhancer.py --suggest-trending --count 6 --apply --target 39_Trending_Java_AI_QA.md

  # 4. Expand a thin existing module (e.g. Flyway/Liquibase or Docker/K8s)
  python topic_enhancer.py --enhance-file 22_Database_Migrations_Flyway_Liquibase.md --count 4
"""

from __future__ import annotations

import argparse
import os
import re
from pathlib import Path

from dotenv import load_dotenv
from google import genai

from script_generator import DEFAULT_FALLBACK_MODELS, DEFAULT_GEMINI_MODEL
from topic_picker import discover_all_topics, resolve_notes_dir

PROJECT_ROOT = Path(__file__).resolve().parent


def _get_client() -> tuple[genai.Client, list[str]]:
    load_dotenv(PROJECT_ROOT / ".env", override=False)
    api_key = os.getenv("GEMINI_API_KEY")
    if not api_key:
        raise EnvironmentError("GEMINI_API_KEY is required in .env.")
    primary = os.getenv("GEMINI_MODEL") or DEFAULT_GEMINI_MODEL
    if primary.startswith("gemini-2.5"):
        primary = DEFAULT_GEMINI_MODEL
    chain: list[str] = []
    for m in (primary, *DEFAULT_FALLBACK_MODELS):
        if m not in chain:
            chain.append(m)
    client = genai.Client(
        api_key=api_key,
        http_options={"timeout": 90_000, "retry_options": {"attempts": 1}},
    )
    return client, chain


def _call_gemini_markdown(prompt: str) -> str:
    client, chain = _get_client()
    last_err: Exception | None = None
    for model in chain:
        try:
            resp = client.interactions.create(model=model, input=prompt)
            if resp.output_text:
                return resp.output_text.strip()
        except Exception as exc:
            last_err = exc
            if any(tok in str(exc).lower() for tok in ("503", "service_unavailable", "high demand")):
                continue
            raise
    raise RuntimeError(f"All Gemini models failed: {last_err}")


def audit_notes(notes_dir: Path) -> None:
    topics = discover_all_topics(notes_dir)
    by_file: dict[str, list] = {}
    for t in topics:
        by_file.setdefault(t.source_file, []).append(t)

    thin_modules = []
    no_code_count = 0

    print(f"Notes repository: {notes_dir}")
    print(f"Total modules parsed: {len(by_file)} | Total topics: {len(topics)}\n")
    print(f"{'MODULE':<46} {'TOPICS':>6} {'WITH CODE':>10} {'STATUS'}")
    print("-" * 78)

    for fname in sorted(by_file.keys()):
        items = by_file[fname]
        with_code = sum(1 for t in items if t.code_snippets)
        no_code_count += len(items) - with_code
        flag = "NEEDS EXPANSION" if len(items) < 4 else ("ADD CODE" if with_code < len(items) // 2 else "OK")
        if len(items) < 4:
            thin_modules.append((fname, len(items)))
        print(f"{fname:<46} {len(items):>6} {with_code:>10}  {flag}")

    print("\nSummary:")
    print(f"  - Topics without code snippets: {no_code_count}")
    print(f"  - Thin modules (< 4 topics):    {len(thin_modules)}")
    if thin_modules:
        print("\nRecommended next command:")
        top = thin_modules[0][0]
        print(f"  python topic_enhancer.py --enhance-file {top} --count 4")


def suggest_trending(notes_dir: Path, theme: str, count: int, apply: bool, target: str) -> None:
    existing_files = sorted(p.name for p in notes_dir.glob("*.md"))
    prompt = f"""Generate {count} fresh, senior-level Java / Spring Boot interview Q&A topics focused on:
"{theme}"

Formatting rules (MUST match the repository style exactly so topic_picker.py parses every question):
- Start the module with: `# 39. {theme}`
- Include a short `## 📌 Chapter Overview`
- Use `### Q1. ...`, `### Q2. ...`, up to `### Q{count}. ...`
- Under every question include:
  - `**Answer:**` (clear, crisp, interview-ready)
  - A compact Java code example (<= 20 lines) inside ```java ... ```
  - A 1-line `> [!TIP]` senior gotcha or trade-off (ideal for interactive quiz/Shorts videos!)
- Do NOT repeat basic topics already covered in files: {', '.join(existing_files[:10])} ... {', '.join(existing_files[-5:])}
- Output pure Markdown only.
"""
    md = _call_gemini_markdown(prompt)
    out_path = notes_dir / target
    if apply:
        out_path.write_text(md + "\n", encoding="utf-8")
        print(f"WROTE {out_path} ({len(md)} chars)")
        print("Review it, then commit/push in your java-interview-preparation repo when ready.")
    else:
        print("=== DRY-RUN PREVIEW (pass --apply to write file) ===")
        print(f"Target path: {out_path}\n")
        print(md[:3500])
        if len(md) > 3500:
            print(f"\n... [{len(md) - 3500} more chars omitted in preview]")


def enhance_file(notes_dir: Path, filename: str, count: int, apply: bool) -> None:
    target = notes_dir / filename
    if not target.exists():
        raise FileNotFoundError(f"Module not found: {target}")

    existing_text = target.read_text(encoding="utf-8")
    existing_qs = [int(m.group(1)) for m in re.finditer(r"(?m)^###\s+Q(\d+)[.:]", existing_text)]
    next_q = (max(existing_qs) + 1) if existing_qs else 1

    prompt = f"""You are expanding an existing senior Java interview markdown module: `{filename}`.
Add {count} NEW, high-impact, interactive interview Q&As starting from `### Q{next_q}.` through `### Q{next_q + count - 1}.`.

Rules:
- Match the repository style: `### Qn. Question?`, `**Answer:**`, concise Java/YAML/SQL code block, and a `> [!TIP]` senior gotcha or quick quiz prompt.
- Do NOT duplicate topics already present in the existing content below.
- Return ONLY the new markdown section to append (no wrapper fences).

EXISTING MODULE:
{existing_text[:5000]}
"""
    addition = _call_gemini_markdown(prompt)
    if apply:
        updated = existing_text.rstrip() + "\n\n---\n\n" + addition + "\n"
        target.write_text(updated, encoding="utf-8")
        print(f"APPENDED {count} new Q&As (starting Q{next_q}) to {target}")
        print("Review the diff, then commit/push in your java-interview-preparation repo when ready.")
    else:
        print("=== DRY-RUN PREVIEW (pass --apply to append) ===")
        print(f"Target file: {target} (starting Q{next_q})\n")
        print(addition[:3500])


def main() -> None:
    parser = argparse.ArgumentParser(description="Audit and expand java-interview-preparation notes.")
    parser.add_argument("--notes-dir", default=None, help="Path to java-interview-preparation repo.")
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--audit", action="store_true", help="Report thin modules & missing code snippets.")
    group.add_argument("--suggest-trending", action="store_true", help="Generate trending interview Q&As.")
    group.add_argument("--enhance-file", help="Append new Q&As to an existing markdown module.")
    parser.add_argument("--topic", default="Trending Java 25-27, Spring Boot 4, Spring AI 2.0 & MCP Interviews", help="Theme for --suggest-trending.")
    parser.add_argument("--count", type=int, default=5, help="Number of Q&As to generate (default: 5).")
    parser.add_argument("--target", default="39_Trending_Java_AI_QA.md", help="Output filename for --suggest-trending.")
    parser.add_argument("--apply", action="store_true", help="Write changes to the notes repository (default is dry-run preview).")
    args = parser.parse_args()

    notes_dir = resolve_notes_dir(args.notes_dir)
    if args.audit:
        audit_notes(notes_dir)
    elif args.suggest_trending:
        suggest_trending(notes_dir, args.topic, args.count, args.apply, args.target)
    else:
        enhance_file(notes_dir, args.enhance_file, args.count, args.apply)


if __name__ == "__main__":
    main()
