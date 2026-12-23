"""Parse Java interview markdown notes and pick the next unpublished topic."""

from __future__ import annotations

import argparse
import json
import os
import re
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Iterable

PROJECT_ROOT = Path(__file__).resolve().parent
DEFAULT_STATE_FILE = PROJECT_ROOT / "published_topics.json"


def resolve_notes_dir(explicit: str | Path | None = None) -> Path:
    """Resolve the Java interview notes repository directory.

    Priority:
      1. Explicit argument (--notes-dir)
      2. NOTES_REPO_PATH environment variable
      3. ./notes (used in GitHub Actions CI after checking out the notes repo)
      4. ../java-interview-preparation (sibling checkout for local development)
    """
    candidates: list[Path] = []
    if explicit:
        candidates.append(Path(explicit))
    env_path = os.getenv("NOTES_REPO_PATH")
    if env_path:
        candidates.append(Path(env_path))
    candidates.extend([
        PROJECT_ROOT / "notes",
        PROJECT_ROOT.parent / "java-interview-preparation",
    ])
    for candidate in candidates:
        resolved = candidate.expanduser().resolve()
        if resolved.is_dir() and any(resolved.glob("*.md")):
            return resolved
    checked = ", ".join(str(c) for c in candidates)
    raise FileNotFoundError(
        f"Could not locate markdown interview notes repository. Checked: {checked}. "
        f"Set NOTES_REPO_PATH or pass --notes-dir."
    )

EXCLUDED_FILES = {
    "README.md",
    "STUDY_ROADMAP.md",
    "QUICK_REVISION.md",
    "00_Study_Roadmap.md",
    "37_Quick_Revision_Checklist.md",
}

IGNORED_HEADING_SUBSTRINGS = (
    "chapter overview",
    "navigation",
    "next chapter",
    "return to master index",
    "table of contents",
    "suggested implementation roadmap",
)

CODE_BLOCK_RE = re.compile(r"```([a-zA-Z0-9_+-]*)\r?\n(.*?)```", re.DOTALL)
MODULE_TITLE_RE = re.compile(r"^#\s+(?:\d+\.\s*)?(.+)$", re.MULTILINE)
MODULE_NUM_RE = re.compile(r"^(\d+)_")

Q_HEADING_RE = re.compile(r"^###\s+(Q\d+[.:]?\s+.+)$", re.MULTILINE)
PROBLEM_HEADING_RE = re.compile(r"^###\s+(Problem\s+\d+:\s*.+)$", re.MULTILINE)
INCIDENT_HEADING_RE = re.compile(r"^##\s+(Incident\s+\d+:\s*.+)$", re.MULTILINE)
NUMBERED_H3_RE = re.compile(r"^###\s+(\d+\.\s+.+)$", re.MULTILINE)
H3_HEADING_RE = re.compile(r"^###\s+(.+)$", re.MULTILINE)


@dataclass
class Topic:
    """Single interview topic/question extracted from repository notes."""

    topic_id: str
    source_file: str
    module_number: int
    module_title: str
    question: str
    body_markdown: str
    code_snippets: list[str] = field(default_factory=list)
    raw_excerpt: str = ""

    def to_dict(self) -> dict:
        return asdict(self)


def _slugify(text: str, max_len: int = 64) -> str:
    cleaned = re.sub(r"`([^`]*)`", r"\1", text)
    cleaned = re.sub(r"[^a-zA-Z0-9]+", "-", cleaned).strip("-").lower()
    return cleaned[:max_len].strip("-") or "topic"


def _strip_markdown_heading(text: str) -> str:
    cleaned = re.sub(r"[*_`]+", "", text)
    cleaned = re.sub(r"\$[^$]+\$", "", cleaned)
    cleaned = re.sub(r"\s+", " ", cleaned).strip()
    return cleaned


def _extract_code_snippets(markdown: str) -> list[str]:
    java_blocks: list[str] = []
    other_blocks: list[str] = []
    for match in CODE_BLOCK_RE.finditer(markdown):
        lang = match.group(1).strip().lower()
        code = match.group(2).strip()
        if not code:
            continue
        if lang in ("java", "kotlin"):
            java_blocks.append(code)
        elif lang in ("properties", "yaml", "yml", "xml", "sql", "bash", "sh", "json"):
            other_blocks.append(code)
    return java_blocks or other_blocks


def _slice_sections(content: str, pattern: re.Pattern[str], boundary_prefix: str = "##") -> list[tuple[str, str]]:
    """Slice markdown into (heading_text, section_body) tuples."""
    matches = list(pattern.finditer(content))
    sections: list[tuple[str, str]] = []
    for idx, match in enumerate(matches):
        heading = match.group(1).strip()
        if any(skip in heading.lower() for skip in IGNORED_HEADING_SUBSTRINGS):
            continue
        start = match.end()
        end = matches[idx + 1].start() if idx + 1 < len(matches) else len(content)
        # Also stop at an earlier horizontal rule or higher-level heading if present
        body = content[start:end]
        next_boundary = re.search(rf"(?m)^{re.escape(boundary_prefix)}\s+", body)
        if next_boundary and boundary_prefix == "##" and pattern is not INCIDENT_HEADING_RE:
            body = body[: next_boundary.start()]
        body = re.sub(r"\n---\s*$", "", body.strip()).strip()
        if len(body) < 80:
            continue
        sections.append((heading, body))
    return sections


def parse_markdown_file(file_path: Path, source_label: str | None = None) -> list[Topic]:
    """Extract all interview topics from a single markdown module file."""
    content = file_path.read_text(encoding="utf-8")
    name = source_label or file_path.name
    num_match = MODULE_NUM_RE.match(file_path.name)
    module_number = int(num_match.group(1)) if num_match else 999
    if "/" in name:
        folder = name.split("/", 1)[0]
        # Keep nested section modules (e.g. dsa/) on distinct module buckets from root 01..06
        folder_offset = sum(ord(ch) for ch in folder) % 100 * 10 + 1000
        module_number = folder_offset + module_number
    title_match = MODULE_TITLE_RE.search(content)
    module_title = _strip_markdown_heading(title_match.group(1)) if title_match else file_path.stem

    # Strategy 1: Standard `### Q1.` Q&A modules (majority of repository)
    sections = _slice_sections(content, Q_HEADING_RE)
    # Strategy 2: Coding challenges (`### Problem 1:`)
    if not sections:
        sections = _slice_sections(content, PROBLEM_HEADING_RE)
    # Strategy 3: Production incidents (`## Incident 1:`)
    if not sections:
        sections = _slice_sections(content, INCIDENT_HEADING_RE, boundary_prefix="## Incident")
    # Strategy 4: Numbered `### 1.` sections (e.g., SOLID principles)
    if not sections:
        sections = _slice_sections(content, NUMBERED_H3_RE)
    # Strategy 5: General substantial `###` sections
    if not sections:
        sections = _slice_sections(content, H3_HEADING_RE)

    topics: list[Topic] = []
    seen_ids: set[str] = set()
    for heading, body in sections:
        clean_question = _strip_markdown_heading(heading)
        slug = _slugify(clean_question)
        topic_id = f"{name}::{slug}"
        if topic_id in seen_ids:
            suffix = 2
            while f"{topic_id}-{suffix}" in seen_ids:
                suffix += 1
            topic_id = f"{topic_id}-{suffix}"
        seen_ids.add(topic_id)

        snippets = _extract_code_snippets(body)
        raw_excerpt = f"# {module_title}\n\n### {clean_question}\n\n{body}"
        if len(raw_excerpt) > 4500:
            raw_excerpt = raw_excerpt[:4500].rstrip() + "\n... [truncated]"

        topics.append(
            Topic(
                topic_id=topic_id,
                source_file=name,
                module_number=module_number,
                module_title=module_title,
                question=clean_question,
                body_markdown=body,
                code_snippets=snippets,
                raw_excerpt=raw_excerpt,
            )
        )
    return topics


def discover_all_topics(repo_root: Path | None = None) -> list[Topic]:
    """Scan all eligible markdown modules (including subfolders like dsa/) in sequential order."""
    notes_dir = repo_root if repo_root is not None else resolve_notes_dir()
    ignored_dirs = {".git", ".idea", ".vscode", ".venv", "venv", "output", "node_modules"}
    md_files: list[tuple[Path, str]] = []
    for p in notes_dir.rglob("*.md"):
        rel = p.relative_to(notes_dir)
        if any(part in ignored_dirs for part in rel.parts):
            continue
        if p.name in EXCLUDED_FILES:
            continue
        rel_label = rel.as_posix()
        md_files.append((p, rel_label))

    md_files.sort(
        key=lambda pair: (
            0 if "/" not in pair[1] else 1,
            pair[1].split("/", 1)[0] if "/" in pair[1] else "",
            int(MODULE_NUM_RE.match(pair[0].name).group(1)) if MODULE_NUM_RE.match(pair[0].name) else 999,
            pair[1],
        )
    )
    all_topics: list[Topic] = []
    for md_file, rel_label in md_files:
        all_topics.extend(parse_markdown_file(md_file, source_label=rel_label))
    return all_topics


def load_state(state_file: Path = DEFAULT_STATE_FILE) -> dict:
    if not state_file.exists():
        return {"schema_version": 1, "published": []}
    data = json.loads(state_file.read_text(encoding="utf-8"))
    if "published" not in data or not isinstance(data["published"], list):
        data["published"] = []
    return data


def save_state(state: dict, state_file: Path = DEFAULT_STATE_FILE) -> None:
    """Write state atomically to avoid corrupting published_topics.json."""
    state_file.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = state_file.with_suffix(".tmp")
    tmp_path.write_text(json.dumps(state, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    os.replace(tmp_path, state_file)


def _normalize_topic_key(topic_id: str) -> str:
    """Compare topic IDs ignoring folder prefixes so moving files never re-publishes old topics."""
    if "::" in topic_id:
        source, slug = topic_id.split("::", 1)
        return f"{Path(source).name}::{slug}"
    return topic_id


def get_published_ids(state: dict) -> set[str]:
    ids: set[str] = set()
    for entry in state.get("published", []):
        if isinstance(entry, dict) and "topic_id" in entry:
            ids.add(entry["topic_id"])
            ids.add(_normalize_topic_key(entry["topic_id"]))
    return ids


def _interleave_by_module(topics: Iterable[Topic]) -> list[Topic]:
    """Round-robin across modules so daily reels stay varied (Core Java, Spring, JVM, AI, etc.)."""
    buckets: dict[int, list[Topic]] = {}
    for topic in topics:
        buckets.setdefault(topic.module_number, []).append(topic)
    ordered_keys = sorted(buckets.keys())
    interleaved: list[Topic] = []
    depth = 0
    while True:
        added = False
        for key in ordered_keys:
            bucket = buckets[key]
            if depth < len(bucket):
                interleaved.append(bucket[depth])
                added = True
        if not added:
            break
        depth += 1
    return interleaved


def pick_next_topic(
    repo_root: Path | None = None,
    state_file: Path = DEFAULT_STATE_FILE,
    topic_id: str | None = None,
    interleave: bool = True,
) -> Topic:
    """Select the next unpublished topic, or a specific topic when topic_id is provided."""
    notes_dir = repo_root if repo_root is not None else resolve_notes_dir()
    all_topics = discover_all_topics(notes_dir)
    if not all_topics:
        raise RuntimeError(f"No interview topics found in {notes_dir}")

    if topic_id:
        for topic in all_topics:
            if topic.topic_id == topic_id or topic_id.lower() in topic.topic_id.lower():
                return topic
        raise ValueError(f"Topic ID not found: {topic_id}")

    state = load_state(state_file)
    published_ids = get_published_ids(state)
    ordered = _interleave_by_module(all_topics) if interleave else all_topics

    for topic in ordered:
        if topic.topic_id not in published_ids and _normalize_topic_key(topic.topic_id) not in published_ids:
            return topic

    raise RuntimeError(
        f"All {len(all_topics)} topics in {repo_root} have already been published! "
        f"Check {state_file}."
    )


def mark_published(
    topic: Topic,
    title: str,
    youtube_video_id: str | None = None,
    instagram_media_id: str | None = None,
    state_file: Path = DEFAULT_STATE_FILE,
) -> dict:
    """Record a topic as published in published_topics.json."""
    state = load_state(state_file)
    published_ids = get_published_ids(state)
    entry = {
        "topic_id": topic.topic_id,
        "source_file": topic.source_file,
        "question": topic.question,
        "title": title,
        "youtube_video_id": youtube_video_id,
        "instagram_media_id": instagram_media_id,
        "published_at": datetime.now(timezone.utc).isoformat(),
    }
    if topic.topic_id in published_ids:
        state["published"] = [e for e in state["published"] if e.get("topic_id") != topic.topic_id]
    state["published"].append(entry)
    save_state(state, state_file)
    return entry


def main() -> None:
    parser = argparse.ArgumentParser(description="Inspect and pick Java interview topics.")
    parser.add_argument("--stats", action="store_true", help="Print topic counts across all markdown files.")
    parser.add_argument("--next", action="store_true", help="Print the next unpublished topic as JSON.")
    parser.add_argument("--topic-id", help="Look up a specific topic ID.")
    parser.add_argument("--notes-dir", help="Path to java-interview-preparation notes repo.")
    args = parser.parse_args()

    notes_dir = resolve_notes_dir(args.notes_dir)

    if args.stats:
        topics = discover_all_topics(notes_dir)
        published_entries = load_state().get("published", [])
        published_count = len(published_entries)
        by_file: dict[str, int] = {}
        for t in topics:
            by_file[t.source_file] = by_file.get(t.source_file, 0) + 1
        print(f"Notes directory:         {notes_dir}")
        print(f"Total topics discovered: {len(topics)}")
        print(f"Published topics:        {published_count}")
        print(f"Remaining topics:        {len(topics) - published_count}")
        print("\nTopics per module:")
        for fname, count in by_file.items():
            print(f"  {fname:<46} {count:>3}")
        return

    topic = pick_next_topic(repo_root=notes_dir, topic_id=args.topic_id)
    print(json.dumps(topic.to_dict(), indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()
