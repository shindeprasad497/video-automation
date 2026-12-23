"""Generate dynamic-length, interactive video scripts, visual beats, Java snippets, and SEO via Gemini."""

from __future__ import annotations

import logging
import os
import re
import time
from typing import Any, Literal

from google import genai
from pydantic import BaseModel, Field

from topic_picker import Topic

logger = logging.getLogger(__name__)

# Note: gemini-2.5-flash is legacy/deprecated in the current google-genai SDK;
# default to gemini-4-hydrogen with automatic failover to lighter models on 503 spikes.
DEFAULT_GEMINI_MODEL = "gemini-4-hydrogen"
DEFAULT_FALLBACK_MODELS = ("gemini-3.5-flash-lite", "gemini-3.1-flash-lite")

MAX_DURATION_SECONDS = 120

VideoFormat = Literal["quick_tip", "deep_dive", "quiz_qa", "trending"]

SYSTEM_INSTRUCTION = """You are a senior Java & Spring Boot educator creating highly interactive, retention-focused vertical videos for YouTube Shorts and Instagram Reels.

Duration & Format Flexibility (STRICTLY <= 120 seconds, NEVER pad unnecessarily):
- Choose the ideal length naturally based on topic complexity:
  - `quick_tip` (35-50s, ~60-85 spoken words): single gotcha, keyword, or fast interview trick.
  - `deep_dive` (65-100s, ~115-175 spoken words): internals, architecture, concurrency, Spring, or system design.
  - `quiz_qa` (45-75s, ~80-130 spoken words): interactive interview Q&A challenge with A/B/C choices + reveal + explanation.
  - `trending` (50-90s, ~90-155 spoken words): modern/trending Java 25-27, Virtual Threads, Spring Boot 4, Spring AI 2.0, MCP.
- Hard ceiling: NEVER exceed 190 total spoken words (videos must stay under 2 minutes).

Style & Interactivity Rules:
- Calm, clear, authoritative Indian-English educator tone — conversational, zero cringe hype.
- Technically accurate for Java 21 / Java 25 LTS & Spring Boot.
- Do NOT write markdown symbols (*, #, backticks), emojis, or stage directions inside spoken narration fields.
- Populate rich visual elements so the screen is ALIVE from second 0 (never an empty screen!):
  - `flow_nodes`: 3-4 short labels (2-3 words each) showing the mental flow diagram (e.g. ["Source .java", "javac", "Bytecode", "JVM"]).
  - `concept_steps`: 3 short visual cards (short title + concise <= 10-word detail) displayed during Core Concept.
  - `comparison`: crisp "Common Trap" vs "Senior Answer" contrast displayed during Pro Tip.
  - `quiz`: REQUIRED when `format_type == 'quiz_qa'`, optional otherwise (3 concise A/B/C options, 0-based `correct_index`, short explanation).
- Keep `code_snippet` compact, syntactically valid, <= 16 lines, <= 50 chars/line, no markdown fences.
- Ensure `youtube_title` is STRICTLY under 100 characters and contains `#shorts`.
- Provide 10 to 12 high-reach Java/Spring/coding hashtags (each starting with `#`, no spaces).
"""


class ConceptStep(BaseModel):
    label: str = Field(description="Short 2-4 word card title.")
    detail: str = Field(description="Concise 5-10 word explanation shown on screen.")


class ComparisonCard(BaseModel):
    bad_label: str = Field(description="Short label like 'Common Trap' or 'Avoid'.")
    bad_text: str = Field(description="Short mistake/anti-pattern (max 12 words).")
    good_label: str = Field(description="Short label like 'Senior Answer' or 'Better'.")
    good_text: str = Field(description="Short production-grade best practice (max 12 words).")


class QuizBlock(BaseModel):
    question: str = Field(description="Crisp single-sentence interview quiz question (max 14 words).")
    options: list[str] = Field(description="Exactly 3 concise answer choices, e.g. ['A) ...', 'B) ...', 'C) ...'].")
    correct_index: int = Field(description="0-based index of the correct option (0, 1, or 2).")
    explanation: str = Field(description="One-line takeaway explaining why (max 14 words).")


class VideoScript(BaseModel):
    """Structured output schema returned by Gemini."""

    format_type: VideoFormat = Field(
        description="Best format for this topic: quick_tip, deep_dive, quiz_qa, or trending."
    )
    topic_badge: str = Field(
        description="Short uppercase category pill (2-3 words), e.g. 'JAVA CONCURRENCY', 'SPRING AI 2.0', 'JVM TUNING'."
    )
    hook: str = Field(
        description="Spoken hook (first 5-8s). Pose a sharp question, myth-buster, or challenge."
    )
    hook_callout: str = Field(
        description="Short punchy on-screen hook stat or question line (max 8 words) animated immediately at 0:00."
    )
    core_concept: str = Field(
        description="Spoken core concept explanation."
    )
    flow_nodes: list[str] = Field(
        description="3 to 4 short labels (max 3 words each) for an animated left-to-right flow diagram."
    )
    concept_steps: list[ConceptStep] = Field(
        description="3 concise visual takeaway cards revealed sequentially during Core Concept."
    )
    code_walkthrough: str = Field(
        description="Spoken walkthrough explaining what the on-screen Java code does."
    )
    pro_tip: str = Field(
        description="Spoken senior interview tip, gotcha, or trade-off."
    )
    comparison: ComparisonCard = Field(
        description="Visual Trap vs Senior Answer card shown during Pro Tip."
    )
    quiz: QuizBlock | None = Field(
        default=None,
        description="Optional interactive Q&A quiz block (required for quiz_qa format).",
    )
    cta: str = Field(
        description="Spoken call to action (ask viewers to comment their answer or save/follow)."
    )
    full_script: str = Field(
        description="Exact concatenation of hook, core_concept, code_walkthrough, pro_tip, and cta (max 190 words)."
    )
    code_filename: str = Field(
        description="Realistic Java filename shown in the IDE tab, e.g. 'VirtualThreadDemo.java'."
    )
    code_snippet: str = Field(
        description="Clean, valid Java snippet for on-screen display. Max 16 lines, max 50 chars per line, no fences."
    )
    highlight_lines: list[int] = Field(
        description="1-based line numbers in code_snippet to glow-highlight (1 to 4 lines)."
    )
    cover_headline: str = Field(
        description="Bold thumbnail headline (3-6 words max, high contrast, no hashtags)."
    )
    cover_subtext: str = Field(
        description="Short subtitle for thumbnail (max 70 chars)."
    )
    youtube_title: str = Field(
        description="SEO-optimized YouTube Shorts title strictly under 100 characters, MUST include '#shorts'."
    )
    youtube_description: str = Field(
        description="SEO-optimized YouTube description with summary, timestamps, and hashtags."
    )
    instagram_caption: str = Field(
        description="Engaging Instagram Reels caption with quick takeaways, question prompt, and hashtags."
    )
    hashtags: list[str] = Field(
        description="Exactly 10 to 12 high-reach Java/Spring/coding hashtags, each starting with '#'."
    )
    estimated_seconds: int = Field(
        description="Estimated spoken duration in seconds (35 to 115, strictly <= 120)."
    )

    def segment_list(self) -> list[tuple[str, str]]:
        segments = [
            ("HOOK", self.hook.strip()),
            ("CORE CONCEPT", self.core_concept.strip()),
            ("CODE EXAMPLE", self.code_walkthrough.strip()),
        ]
        if self.quiz and self.format_type == "quiz_qa":
            segments.append(("QUICK QUIZ", f"{self.quiz.question} {self.quiz.explanation}".strip()))
        segments.append(("PRO TIP", self.pro_tip.strip()))
        segments.append(("FOLLOW", self.cta.strip()))
        return [(k, v) for k, v in segments if v]


def format_duration_badge(seconds: float, format_type: str = "deep_dive") -> str:
    """Build dynamic pill badge text matching actual audio length and video format."""
    prefix_map = {
        "quick_tip": "QUICK TIP",
        "deep_dive": "JAVA INTERVIEW",
        "quiz_qa": "JAVA QUIZ",
        "trending": "TRENDING JAVA",
    }
    prefix = prefix_map.get(format_type, "JAVA INTERVIEW")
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


def _postprocess_script(script: VideoScript) -> VideoScript:
    script.topic_badge = script.topic_badge.strip().upper()[:28] or "JAVA INTERVIEW"
    script.hook = _clean_spoken(script.hook)
    script.hook_callout = _clean_spoken(script.hook_callout)[:56] or script.cover_headline
    script.core_concept = _clean_spoken(script.core_concept)
    script.code_walkthrough = _clean_spoken(script.code_walkthrough)
    script.pro_tip = _clean_spoken(script.pro_tip)
    script.cta = _clean_spoken(script.cta)

    # Guarantee flow nodes & concept steps are compact and never empty
    script.flow_nodes = [_clean_spoken(n)[:22] for n in script.flow_nodes if n.strip()][:4]
    if len(script.flow_nodes) < 2:
        script.flow_nodes = ["Input", "Process", "Result"]

    script.concept_steps = script.concept_steps[:3]
    if not script.concept_steps:
        script.concept_steps = [
            ConceptStep(label="Core Idea", detail=script.cover_subtext[:55]),
        ]

    if script.quiz:
        script.quiz.options = [o.strip() for o in script.quiz.options if o.strip()][:3]
        if len(script.quiz.options) < 3:
            script.quiz = None
        else:
            script.quiz.correct_index = max(0, min(2, int(script.quiz.correct_index)))

    # Rebuild full_script cleanly so spoken audio matches segments 1:1
    parts = [script.hook, script.core_concept, script.code_walkthrough]
    if script.quiz and script.format_type == "quiz_qa":
        quiz_line = f"Quick quiz: {script.quiz.question} " + " ".join(script.quiz.options)
        parts.append(_clean_spoken(quiz_line))
    parts.extend([script.pro_tip, script.cta])
    script.full_script = " ".join(p for p in parts if p)

    # Guardrail: keep narration strictly under ~2 minutes (~195 words at -5% pace -> ~111s)
    words = script.full_script.split()
    if len(words) > 195:
        logger.warning("Generated script had %d words; trimming pro_tip/walkthrough context slightly.", len(words))
        script.full_script = " ".join(words[:195])

    script.code_snippet = _normalize_code(script.code_snippet)
    line_count = max(1, len(script.code_snippet.splitlines()))
    script.highlight_lines = [ln for ln in script.highlight_lines if 1 <= ln <= line_count][:4]
    if not script.highlight_lines:
        script.highlight_lines = [min(2, line_count)]

    if not script.code_filename.endswith(".java"):
        base = re.sub(r"[^a-zA-Z0-9]", "", script.code_filename) or "InterviewDemo"
        script.code_filename = f"{base}.java"

    # Enforce YouTube Shorts title constraints (<= 100 chars and contains #shorts)
    title = script.youtube_title.strip()
    if "#shorts" not in title.lower():
        title = f"{title} #shorts"
    if len(title) > 100:
        suffix = " #shorts"
        base = re.sub(r"\s*#shorts\b", "", title, flags=re.IGNORECASE).strip()
        title = base[: 100 - len(suffix)].rstrip(" :-|") + suffix
    script.youtube_title = title

    # Normalize 10-12 hashtags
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
        "#Java",
        "#JavaInterview",
        "#SpringBoot",
        "#BackendDeveloper",
        "#SoftwareEngineering",
        "#CodingInterview",
        "#JavaDeveloper",
        "#LearnJava",
        "#SystemDesign",
        "#Programming",
        "#TechShorts",
        "#Shorts",
    ]
    for fb in fallback_tags:
        if len(tags) >= 10:
            break
        if fb.lower() not in seen:
            seen.add(fb.lower())
            tags.append(fb)
    script.hashtags = tags[:12]

    word_count = len(script.full_script.split())
    # Measured empirically with en-IN-NeerjaNeural at -5% rate (~1.75 words/sec incl. pauses)
    script.estimated_seconds = max(30, min(MAX_DURATION_SECONDS, round(word_count / 1.75)))
    return script


def build_prompt(topic: Topic, mode: str = "auto") -> str:
    mode_instructions = {
        "auto": (
            "Choose the BEST `format_type` for this topic (`quick_tip` 35-50s, `deep_dive` 65-100s, "
            "`quiz_qa` 45-75s, or `trending` 50-90s). Match depth naturally — never exceed 190 words / 2 minutes."
        ),
        "standard": (
            "Use `format_type` = `quick_tip` (if simple, 60-85 words) or `deep_dive` (if complex, 115-165 words)."
        ),
        "quiz_qa": (
            "Use `format_type` = `quiz_qa`. Make it an engaging interactive Q&A challenge! Populate `quiz` with "
            "a tricky interview question, 3 concise options (`A) ...`, `B) ...`, `C) ...`), `correct_index`, and a crisp explanation. "
            "Invite viewers to pause/comment their guess before revealing the answer. Keep total under 145 words."
        ),
        "trending": (
            "Use `format_type` = `trending`. Connect this topic to what interviewers ask right now in modern Java 25 LTS / "
            "Spring Boot 4 / Spring AI / cloud-native backends. Keep total 95-155 words."
        ),
    }
    directive = mode_instructions.get(mode, mode_instructions["auto"])

    return f"""Convert the following Java interview note from module "{topic.module_title}" ({topic.source_file}) into an interactive vertical video script (max 2 minutes, NOT locked to 60s), rich on-screen visual beats, Java code snippet, and SEO package.

FORMAT & LENGTH DIRECTIVE:
{directive}

VISUAL INTERACTIVITY RULES (make every second alive!):
- `hook_callout`: punchy 3-8 word on-screen visual hook displayed at 0:00.
- `flow_nodes`: 3-4 short labels (2-3 words each) for an animated flow diagram during Core Concept.
- `concept_steps`: 3 concise visual cards (`label` + `detail`) revealed one-by-one.
- `comparison`: crisp `bad_label`/`bad_text` vs `good_label`/`good_text` shown during Pro Tip.
- `code_snippet`: clean, valid Java (max 16 lines, max 50 chars/line) + 1-4 `highlight_lines`.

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
    """Call Gemini Interactions API with structured JSON output and automatic model fallback."""
    resolved_key = api_key or os.getenv("GEMINI_API_KEY")
    if not resolved_key:
        raise EnvironmentError(
            "GEMINI_API_KEY is not set. Add it to .env or GitHub Secrets."
        )

    resolved_model = model or os.getenv("GEMINI_MODEL") or DEFAULT_GEMINI_MODEL
    if resolved_model.startswith("gemini-2.5"):
        logger.warning(
            "Model '%s' is deprecated; substituting '%s'.",
            resolved_model,
            DEFAULT_GEMINI_MODEL,
        )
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

    # Disable long internal SDK retry loops so we fail over promptly on 503 spikes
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
                script = _postprocess_script(script)
                logger.info(
                    "Script ready (%s, format=%s): %d words (~%ds), code=%d lines, title=%r",
                    candidate_model,
                    script.format_type,
                    len(script.full_script.split()),
                    script.estimated_seconds,
                    len(script.code_snippet.splitlines()),
                    script.youtube_title,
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
    """Create a human-readable SEO metadata file without duplicating hashtags."""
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
        f"MODULE: {topic.module_title}",
        f"FORMAT: {script.format_type}",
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
        "SPOKEN SCRIPT",
        "=" * 70,
    ]
    for label, text in script.segment_list():
        lines.append(f"[{label}] {text}")
    lines.extend(
        [
            "",
            "=" * 70,
            f"FLOW NODES: {' -> '.join(script.flow_nodes)}",
            f"CODE SNIPPET ({script.code_filename}) | Highlight lines: {script.highlight_lines}",
            "=" * 70,
            script.code_snippet,
            "",
        ]
    )
    return "\n".join(lines)
