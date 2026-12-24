"""Generate dynamic-length, interactive video scripts with varied themes & stage orders per topic."""

from __future__ import annotations

import logging
import os
import re
import time
from typing import Any, Literal

from google import genai
from pydantic import BaseModel, Field

from themes import LAYOUT_STAGE_ORDERS, pick_default_theme
from topic_picker import Topic

logger = logging.getLogger(__name__)

# Note: gemini-2.5-flash is legacy/deprecated in the current google-genai SDK;
# default to gemini-4-hydrogen with automatic failover to lighter models on 503 spikes.
DEFAULT_GEMINI_MODEL = "gemini-4-hydrogen"
DEFAULT_FALLBACK_MODELS = ("gemini-3.5-flash-lite", "gemini-3.1-flash-lite")

MAX_DURATION_SECONDS = 120

VideoFormat = Literal["quick_tip", "deep_dive", "quiz_qa", "trending"]
ThemeId = Literal[
    "java_amber",
    "spring_emerald",
    "ai_neon",
    "system_blue",
    "security_rose",
    "cloud_teal",
    "dsa_indigo",
    "career_gold",
]
StoryLayout = Literal[
    "standard_explainer",
    "bug_hunt",
    "vs_battle",
    "architecture_flow",
    "star_story",
    "quiz_challenge",
    "concept_only",
]

SYSTEM_INSTRUCTION = """You are a senior Java & Spring Boot educator creating UNIQUE, interactive vertical videos for YouTube Shorts and Instagram Reels.

CRITICAL VARIETY RULE — Every video MUST feel different based on what the topic demands:
1. Pick the best `theme_id`:
   - `java_amber` (Core Java, JDK, Collections, Streams)
   - `spring_emerald` (Spring Core, Boot 3/4, Security, Batch, Annotations)
   - `ai_neon` (Spring AI, Agentic AI, Gen AI, Vector DBs, MCP/A2A)
   - `system_blue` (System Design, Kafka, Distributed Systems, Databases, Redis)
   - `security_rose` (Spot the Bug, OWASP, Incidents, Pitfalls)
   - `cloud_teal` (AWS, Docker, Kubernetes, Linux, Networking, HTTP/3)
   - `dsa_indigo` (DSA internals, Trees, Graphs, Heaps, Sorting, Coding)
   - `career_gold` (Behavioral STAR, Leadership, ADRs, SOLID, Design Patterns)
2. Pick the best `story_layout` (determines the visual stage order!):
   - `bug_hunt` (opens STRAIGHT on buggy code -> Quick Quiz guess -> Bug vs Fix -> Why!) — use for traps & Spot the Bug!
   - `vs_battle` (Hook -> VS Comparison card -> Decision flow -> Code -> CTA) — use for "A vs B" topics!
   - `architecture_flow` (Hook -> Architecture Flow & Steps -> Failure/Scale Fix -> Code/Config -> CTA) — use for System Design / Kafka / AWS / RAG!
   - `star_story` (Hook -> 4-step STAR/Incident Timeline -> Junior vs Senior framing -> CTA, NO forced code box!) — use for Behavioral, Leadership, Post-Mortems!
   - `quiz_challenge` (Hook -> Interactive A/B/C Quiz -> Code Proof -> Concept -> Pro Tip -> CTA)!
   - `concept_only` (Hook -> Flow/Concept -> Pro Tip -> CTA, NO forced code box!) — use for conceptual/process notes!
   - `standard_explainer` (Hook -> Concept -> Code -> Pro Tip -> CTA) — use for classic code tutorials!
3. Duration & Format (STRICTLY <= 120s, ~190 words max, NEVER pad!):
   - `quick_tip` (35-50s, ~60-85 words)
   - `deep_dive` (65-100s, ~115-175 words)
   - `quiz_qa` (45-75s, ~80-130 words)
   - `trending` (50-90s, ~90-155 words)

Style Rules:
- Calm, clear, authoritative Indian-English educator tone — use the note's everyday analogy & real-world use case naturally!
- NO markdown symbols (*, #, backticks), emojis, or stage directions inside spoken narration fields.
- Populate rich visual elements:
  - `flow_nodes`: 3-4 short labels (2-3 words each).
  - `concept_steps`: 3 concise cards (`label` + `detail`).
  - `timeline_steps`: 4 concise cards (for `star_story`, e.g., `S - Situation`, `T - Task`, `A - Action`, `R - Result` or `Symptom`, `Root Cause`, `Fix`, `Metric`).
  - `comparison`: crisp contrast card (for `vs_battle`, make `bad_label` = Option A name & `good_label` = Option B name!; otherwise `Common Trap` vs `Senior Answer`).
  - `quiz`: REQUIRED when `story_layout` is `bug_hunt` or `quiz_challenge` (or `format_type == 'quiz_qa'`).
- Keep `code_snippet` clean, valid Java/YAML/SQL, <= 16 lines, <= 50 chars/line, no fences.
- Ensure `youtube_title` is STRICTLY under 100 chars and includes `#shorts`.
- Provide 10 to 12 high-reach hashtags.
"""


class ConceptStep(BaseModel):
    label: str = Field(description="Short 2-4 word card title.")
    detail: str = Field(description="Concise 5-10 word explanation shown on screen.")


class ComparisonCard(BaseModel):
    bad_label: str = Field(description="Short label like 'Common Trap', 'Avoid', or Option A name for vs_battle.")
    bad_text: str = Field(description="Short text (max 12 words).")
    good_label: str = Field(description="Short label like 'Senior Answer', 'Better', or Option B name for vs_battle.")
    good_text: str = Field(description="Short text (max 12 words).")


class QuizBlock(BaseModel):
    question: str = Field(description="Crisp single-sentence interview quiz question (max 14 words).")
    options: list[str] = Field(description="Exactly 3 concise answer choices, e.g. ['A) ...', 'B) ...', 'C) ...'].")
    correct_index: int = Field(description="0-based index of the correct option (0, 1, or 2).")
    explanation: str = Field(description="One-line takeaway explaining why (max 14 words).")


class VideoScript(BaseModel):
    """Structured output schema returned by Gemini."""

    format_type: VideoFormat = Field(description="quick_tip, deep_dive, quiz_qa, or trending.")
    theme_id: ThemeId = Field(description="Visual color theme matching the topic domain.")
    story_layout: StoryLayout = Field(
        description="Stage sequence layout matching topic demand: standard_explainer, bug_hunt, vs_battle, architecture_flow, star_story, quiz_challenge, or concept_only."
    )
    topic_badge: str = Field(description="Short uppercase category pill (2-3 words).")
    hook: str = Field(description="Spoken hook (first 5-8s). Include relatable analogy or sharp question.")
    hook_callout: str = Field(description="Short punchy on-screen hook line (max 8 words).")
    core_concept: str = Field(description="Spoken core concept / analogy explanation.")
    flow_nodes: list[str] = Field(description="3 to 4 short labels (max 3 words each) for flow diagram.")
    concept_steps: list[ConceptStep] = Field(description="3 concise visual takeaway cards.")
    timeline_steps: list[ConceptStep] = Field(
        default_factory=list,
        description="4 timeline steps (used for star_story: S/T/A/R or Symptom/RCA/Fix/Result).",
    )
    code_walkthrough: str = Field(description="Spoken walkthrough of the code snippet (short if concept_only/star_story).")
    pro_tip: str = Field(description="Spoken senior tip, comparison insight, or production lesson.")
    comparison: ComparisonCard = Field(description="Split contrast card (Trap vs Senior, or Option A vs Option B).")
    quiz: QuizBlock | None = Field(default=None, description="Interactive A/B/C quiz (required for bug_hunt & quiz_challenge).")
    cta: str = Field(description="Spoken CTA (comment answer / save / follow).")
    full_script: str = Field(description="Full spoken narration concatenated in story_layout order (max 190 words).")
    code_filename: str = Field(description="Realistic filename shown in IDE tab, e.g. 'VirtualThreadDemo.java'.")
    code_snippet: str = Field(description="Compact code/config snippet (<=16 lines, <=50 chars/line, no fences).")
    highlight_lines: list[int] = Field(description="1-based key lines to glow-highlight (1 to 4 lines).")
    cover_headline: str = Field(description="Bold thumbnail headline (3-6 words max).")
    cover_subtext: str = Field(description="Short subtitle for thumbnail (max 70 chars).")
    youtube_title: str = Field(description="SEO title strictly under 100 chars, MUST include '#shorts'.")
    youtube_description: str = Field(description="SEO YouTube description with summary and hashtags.")
    instagram_caption: str = Field(description="Engaging Instagram Reels caption with takeaways and hashtags.")
    hashtags: list[str] = Field(description="10 to 12 high-reach hashtags, each starting with '#'.")
    estimated_seconds: int = Field(description="Estimated spoken duration in seconds (35 to 115, strictly <= 120).")

    def stage_order(self) -> list[str]:
        return list(LAYOUT_STAGE_ORDERS.get(self.story_layout, LAYOUT_STAGE_ORDERS["standard_explainer"]))

    def segment_list(self) -> list[tuple[str, str]]:
        """Return spoken (STAGE_LABEL, narration_text) tuples in this video's unique story_layout order."""
        quiz_text = ""
        if self.quiz:
            quiz_text = _clean_spoken(
                f"Quick quiz: {self.quiz.question} {' '.join(self.quiz.options)} "
                f"The right answer is: {self.quiz.explanation}"
            )
        timeline_text = ""
        if self.timeline_steps:
            timeline_text = _clean_spoken(
                " ".join(f"{s.label}: {s.detail}." for s in self.timeline_steps[:4])
            )

        content_map: dict[str, str] = {
            "HOOK": self.hook.strip(),
            "CORE CONCEPT": self.core_concept.strip(),
            "CODE EXAMPLE": self.code_walkthrough.strip(),
            "QUICK QUIZ": quiz_text or self.pro_tip.strip(),
            "TIMELINE": timeline_text or self.core_concept.strip(),
            "PRO TIP": self.pro_tip.strip(),
            "FOLLOW": self.cta.strip(),
        }

        ordered: list[tuple[str, str]] = []
        for stage in self.stage_order():
            text = content_map.get(stage, "").strip()
            if stage == "QUICK QUIZ" and not self.quiz:
                continue
            if text:
                ordered.append((stage, text))
        return ordered


def format_duration_badge(seconds: float, format_type: str = "deep_dive", story_layout: str = "standard_explainer") -> str:
    prefix_map = {
        "bug_hunt": "SPOT THE BUG",
        "vs_battle": "VS BATTLE",
        "architecture_flow": "SYSTEM FLOW",
        "star_story": "SENIOR STORY",
        "quiz_challenge": "JAVA QUIZ",
    }
    fallback_map = {
        "quick_tip": "QUICK TIP",
        "deep_dive": "DEEP DIVE",
        "quiz_qa": "INTERVIEW QUIZ",
        "trending": "TRENDING",
    }
    prefix = prefix_map.get(story_layout) or fallback_map.get(format_type, "JAVA INTERVIEW")
    sec = max(1, int(round(seconds)))
    if sec < 60:
        return f"{prefix} • {sec}S"
    mins, rem = divmod(sec, 60)
    if rem <= 5:
        return f"{prefix} • {mins} MIN"
    return f"{prefix} • {mins}M {rem:02d}S"


def _clean_spoken(text: str) -> str:
    text = re.sub(r"[`*_#]+", "", text)
    text = re.sub(r"\s+", " ", text).strip()
    return text


def _normalize_code(code: str, max_lines: int = 16, max_chars: int = 54) -> str:
    code = re.sub(r"^```[a-zA-Z]*\r?\n|\r?\n```$", "", code.strip())
    lines = code.splitlines()[:max_lines]
    cleaned: list[str] = []
    for line in lines:
        line = line.replace("\t", "    ").rstrip()
        if len(line) > max_chars:
            line = line[: max_chars - 3].rstrip() + "..."
        cleaned.append(line)
    return "\n".join(cleaned)


def _postprocess_script(script: VideoScript, source_file: str = "") -> VideoScript:
    script.topic_badge = script.topic_badge.strip().upper()[:28] or "JAVA INTERVIEW"
    script.hook = _clean_spoken(script.hook)
    script.hook_callout = _clean_spoken(script.hook_callout)[:56] or script.cover_headline
    script.core_concept = _clean_spoken(script.core_concept)
    script.code_walkthrough = _clean_spoken(script.code_walkthrough)
    script.pro_tip = _clean_spoken(script.pro_tip)
    script.cta = _clean_spoken(script.cta)

    # Ensure sensible fallback theme if empty/unrecognized
    if not script.theme_id:
        script.theme_id = pick_default_theme(source_file)  # type: ignore[assignment]

    script.flow_nodes = [_clean_spoken(n)[:22] for n in script.flow_nodes if n.strip()][:4]
    if len(script.flow_nodes) < 2:
        script.flow_nodes = ["Input", "Process", "Output"]

    script.concept_steps = script.concept_steps[:3]
    if not script.concept_steps:
        script.concept_steps = [ConceptStep(label="Core Idea", detail=script.cover_subtext[:55])]

    script.timeline_steps = script.timeline_steps[:4]
    if script.story_layout == "star_story" and len(script.timeline_steps) < 3:
        script.timeline_steps = [
            ConceptStep(label="S — Situation", detail=script.hook_callout[:48]),
            ConceptStep(label="T — Task", detail=script.concept_steps[0].detail),
            ConceptStep(label="A — Action", detail=script.comparison.good_text[:48]),
            ConceptStep(label="R — Result", detail=script.cover_subtext[:48]),
        ]

    if script.quiz:
        script.quiz.options = [o.strip() for o in script.quiz.options if o.strip()][:3]
        if len(script.quiz.options) < 3:
            script.quiz = None
        else:
            script.quiz.correct_index = max(0, min(2, int(script.quiz.correct_index)))

    # If bug_hunt/quiz_challenge lacks a quiz, degrade smoothly to standard_explainer
    if script.story_layout in ("bug_hunt", "quiz_challenge") and not script.quiz:
        script.story_layout = "standard_explainer"

    # Rebuild full_script EXACTLY in story_layout order so audio matches visual transitions 1:1!
    segments = script.segment_list()
    script.full_script = " ".join(text for _, text in segments if text)

    words = script.full_script.split()
    if len(words) > 195:
        logger.warning("Generated script had %d words; trimming cleanly to 195 words.", len(words))
        script.full_script = " ".join(words[:195])

    script.code_snippet = _normalize_code(script.code_snippet)
    line_count = max(1, len(script.code_snippet.splitlines()))
    script.highlight_lines = [ln for ln in script.highlight_lines if 1 <= ln <= line_count][:4]
    if not script.highlight_lines:
        script.highlight_lines = [min(2, line_count)]

    if not any(script.code_filename.endswith(ext) for ext in (".java", ".yml", ".yaml", ".sql", ".xml", ".properties")):
        base = re.sub(r"[^a-zA-Z0-9]", "", script.code_filename) or "InterviewDemo"
        script.code_filename = f"{base}.java"

    title = script.youtube_title.strip()
    if "#shorts" not in title.lower():
        title = f"{title} #shorts"
    if len(title) > 100:
        suffix = " #shorts"
        base = re.sub(r"\s*#shorts\b", "", title, flags=re.IGNORECASE).strip()
        title = base[: 100 - len(suffix)].rstrip(" :-|") + suffix
    script.youtube_title = title

    tags: list[str] = []
    seen: set[str] = set()
    for tag in script.hashtags:
        t = re.sub(r"[^a-zA-Z0-9_]", "", tag.strip())
        if not t:
            continue
        formatted = f"#{t}"
        if formatted.lower() not in seen:
            seen.add(formatted.lower())
            tags.append(formatted)
    fallback_tags = [
        "#Java", "#JavaInterview", "#SpringBoot", "#BackendDeveloper",
        "#SoftwareEngineering", "#CodingInterview", "#SystemDesign",
        "#JavaDeveloper", "#TechShorts", "#Programming", "#Shorts", "#AI",
    ]
    for fb in fallback_tags:
        if len(tags) >= 10:
            break
        if fb.lower() not in seen:
            seen.add(fb.lower())
            tags.append(fb)
    script.hashtags = tags[:12]

    word_count = len(script.full_script.split())
    script.estimated_seconds = max(30, min(MAX_DURATION_SECONDS, round(word_count / 1.75)))
    return script


def build_prompt(topic: Topic, mode: str = "auto") -> str:
    default_theme = pick_default_theme(topic.source_file)
    mode_instructions = {
        "auto": (
            f"Choose the BEST `story_layout` and `format_type` for this specific topic so it feels unique "
            f"(not copy-pasted!). Suggested theme_id: `{default_theme}` (you may pick another if it fits better). "
            f"Total narration <= 190 words / <= 2 minutes."
        ),
        "standard": (
            f"Suggested theme_id: `{default_theme}`. Choose the most fitting `story_layout` "
            f"(`standard_explainer`, `architecture_flow`, `vs_battle`, `star_story`, or `concept_only`)."
        ),
        "quiz_qa": (
            f"Suggested theme_id: `{default_theme}`. Use `format_type` = `quiz_qa` and `story_layout` = "
            f"`bug_hunt` (if code trap) or `quiz_challenge`. MUST populate `quiz` with 3 A/B/C choices."
        ),
        "trending": (
            f"Suggested theme_id: `{default_theme}`. Use `format_type` = `trending` and pick `architecture_flow`, "
            f"`vs_battle`, or `standard_explainer` matching the topic. Connect to modern Java 25 / Spring Boot 4 / AI."
        ),
    }
    directive = mode_instructions.get(mode, mode_instructions["auto"])

    return f"""Convert this interview note from module "{topic.module_title}" ({topic.source_file}) into a DISTINCT, interactive vertical video (<= 2 minutes, NOT locked to 60s).

DIRECTION:
{directive}

Make sure to weave in any Simple Explanation / everyday analogy and Real-World Use Case from the note!

SOURCE NOTE:
{topic.raw_excerpt}
"""


def generate_script(
    topic: Topic,
    mode: str = "auto",
    api_key: str | None = None,
    model: str | None = None,
    max_retries: int = 3,
) -> VideoScript:
    resolved_key = api_key or os.getenv("GEMINI_API_KEY")
    if not resolved_key:
        raise EnvironmentError("GEMINI_API_KEY is not set. Add it to .env or GitHub Secrets.")

    resolved_model = model or os.getenv("GEMINI_MODEL") or DEFAULT_GEMINI_MODEL
    if resolved_model.startswith("gemini-2.5"):
        logger.warning("Model '%s' is deprecated; substituting '%s'.", resolved_model, DEFAULT_GEMINI_MODEL)
        resolved_model = DEFAULT_GEMINI_MODEL

    env_fallbacks = os.getenv("GEMINI_FALLBACK_MODELS", "")
    fallback_models = (
        tuple(m.strip() for m in env_fallbacks.split(",") if m.strip())
        if env_fallbacks
        else DEFAULT_FALLBACK_MODELS
    )
    model_chain: list[str] = []
    for candidate in (resolved_model, *fallback_models):
        if candidate not in model_chain:
            model_chain.append(candidate)

    client = genai.Client(
        api_key=resolved_key,
        http_options={"timeout": 60_000, "retry_options": {"attempts": 1}},
    )
    prompt = build_prompt(topic, mode=mode)
    schema: dict[str, Any] = VideoScript.model_json_schema()

    last_error: Exception | None = None
    for candidate_model in model_chain:
        for attempt in range(1, max_retries + 1):
            try:
                logger.info(
                    "Generating script via Gemini model=%s mode=%s (attempt %d/%d) for topic=%s",
                    candidate_model,
                    mode,
                    attempt,
                    max_retries,
                    topic.topic_id,
                )
                interaction = client.interactions.create(
                    model=candidate_model,
                    system_instruction=SYSTEM_INSTRUCTION,
                    input=prompt,
                    response_format={
                        "type": "text",
                        "mime_type": "application/json",
                        "schema": schema,
                    },
                )
                raw_json = interaction.output_text
                if not raw_json:
                    raise ValueError("Gemini returned empty output_text")

                script = VideoScript.model_validate_json(raw_json)
                script = _postprocess_script(script, source_file=topic.source_file)
                logger.info(
                    "Script ready (%s, theme=%s, layout=%s, format=%s): %d words (~%ds)",
                    candidate_model,
                    script.theme_id,
                    script.story_layout,
                    script.format_type,
                    len(script.full_script.split()),
                    script.estimated_seconds,
                )
                return script
            except Exception as exc:
                last_error = exc
                msg = str(exc)
                logger.warning("Gemini model=%s attempt %d failed: %s", candidate_model, attempt, msg[:220])
                if "503" in msg or "service_unavailable" in msg.lower() or "high demand" in msg.lower():
                    logger.info("Switching immediately to next fallback model...")
                    break
                if attempt < max_retries:
                    time.sleep(2 ** attempt)

    raise RuntimeError(f"Failed to generate script across models {model_chain}: {last_error}") from last_error


def format_seo_text(script: VideoScript, topic: Topic) -> str:
    hashtags_line = " ".join(script.hashtags)
    yt_desc = script.youtube_description.strip()
    if hashtags_line and "#" not in yt_desc:
        yt_desc = f"{yt_desc}\n\n{hashtags_line}"
    ig_cap = script.instagram_caption.strip()
    if hashtags_line and "#" not in ig_cap:
        ig_cap = f"{ig_cap}\n\n{hashtags_line}"

    lines = [
        f"TOPIC ID: {topic.topic_id}",
        f"SOURCE FILE: {topic.source_file}",
        f"FORMAT: {script.format_type} | LAYOUT: {script.story_layout} | THEME: {script.theme_id}",
        f"STAGE ORDER: {' -> '.join(label for label, _ in script.segment_list())}",
        f"QUESTION: {topic.question}",
        f"ESTIMATED DURATION: {script.estimated_seconds}s ({len(script.full_script.split())} words)",
        "",
        "=" * 70,
        "YOUTUBE SHORTS TITLE",
        "=" * 70,
        script.youtube_title,
        f"(Length: {len(script.youtube_title)} / 100 chars)",
        "",
        "=" * 70,
        "YOUTUBE DESCRIPTION",
        "=" * 70,
        yt_desc,
        "",
        "=" * 70,
        "INSTAGRAM REELS CAPTION",
        "=" * 70,
        ig_cap,
        "",
        "=" * 70,
        "COVER TEXT",
        "=" * 70,
        f"Headline: {script.cover_headline}",
        f"Subtext:  {script.cover_subtext}",
        "",
        "=" * 70,
        "SPOKEN SCRIPT (in story_layout order)",
        "=" * 70,
    ]
    for label, text in script.segment_list():
        lines.append(f"[{label}] {text}")
    lines.extend([
        "",
        "=" * 70,
        f"CODE SNIPPET ({script.code_filename}) | Highlight lines: {script.highlight_lines}",
        "=" * 70,
        script.code_snippet,
        "",
    ])
    return "\n".join(lines)
