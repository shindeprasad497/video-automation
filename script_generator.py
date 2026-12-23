"""Generate structured 60-second video scripts, Java snippets, and SEO metadata via Gemini API."""

from __future__ import annotations

import logging
import os
import re
import time
from typing import Any

from google import genai
from pydantic import BaseModel, Field

from topic_picker import Topic

logger = logging.getLogger(__name__)

# Note: gemini-2.5-flash is legacy/deprecated in the current google-genai SDK;
# default to gemini-4-hydrogen (overrideable via GEMINI_MODEL env var).
DEFAULT_GEMINI_MODEL = "gemini-4-hydrogen"
DEFAULT_FALLBACK_MODELS = ("gemini-3.5-flash-lite", "gemini-3.1-flash-lite")

SYSTEM_INSTRUCTION = """You are a senior Java & Spring Boot educator creating crisp, high-retention 60-second vertical videos for YouTube Shorts and Instagram Reels.

Your style:
- Calm, clear, authoritative Indian-English educator tone — spoken naturally, no cringe hype.
- Technically accurate for Java 21 / Java 25 LTS & Spring Boot interviews.
- Short, punchy sentences optimized for a soft female voiceover (`en-IN-NeerjaNeural` at -5% rate).
- Strict spoken word budget: 95 to 105 total words across hook + core_concept + code_walkthrough + pro_tip + cta so the video lands cleanly at 52-59 seconds at -5% speaking rate.
- Do NOT write markdown symbols (*, #, backticks), emojis, or stage directions inside spoken narration fields.
- Keep Java code snippets compact, syntactically valid, self-contained, <= 16 lines, and <= 50 characters per line so they look sharp on a 1080x1920 vertical IDE canvas without line wrapping.
- Ensure `youtube_title` is STRICTLY under 100 characters and contains `#shorts`.
- Provide 10 to 12 high-reach Java/Spring/coding hashtags (each starting with `#`, no spaces).
"""


class VideoScript(BaseModel):
    """Structured output schema returned by Gemini."""

    topic_badge: str = Field(
        description="Short uppercase category pill (2-3 words), e.g. 'JAVA CONCURRENCY', 'SPRING INTERNALS', 'JVM TUNING'."
    )
    hook: str = Field(
        description="Spoken hook for 0-6s (~15 words). Grab attention with a sharp interview question or myth-buster."
    )
    core_concept: str = Field(
        description="Spoken core concept for 6-20s (~35 words). Clear, crisp mental model."
    )
    code_walkthrough: str = Field(
        description="Spoken walkthrough for 20-42s (~50 words). Explain what the on-screen Java snippet does line by line."
    )
    pro_tip: str = Field(
        description="Spoken senior interview tip for 42-52s (~25 words). Mention a gotcha, trade-off, or production insight."
    )
    cta: str = Field(
        description="Spoken call to action for 52-60s (~15 words). Invite saving the reel and following for daily Java prep."
    )
    full_script: str = Field(
        description="Exact concatenation of hook, core_concept, code_walkthrough, pro_tip, and cta (~135-145 words total)."
    )
    code_filename: str = Field(
        description="Realistic Java filename shown in the IDE tab, e.g. 'VirtualThreadDemo.java'."
    )
    code_snippet: str = Field(
        description="Clean, valid Java snippet for on-screen display. Max 16 lines, max 50 chars per line, no markdown fences."
    )
    highlight_lines: list[int] = Field(
        description="1-based line numbers in code_snippet to glow-highlight as key lines (1 to 4 lines)."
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
        description="SEO-optimized YouTube description with 2-sentence summary, timestamp breakdown, and hashtags."
    )
    instagram_caption: str = Field(
        description="Engaging Instagram Reels caption with quick bullet takeaways, save/follow CTA, and hashtags."
    )
    hashtags: list[str] = Field(
        description="Exactly 10 to 12 high-reach Java/Spring/coding hashtags, each starting with '#'."
    )
    estimated_seconds: int = Field(
        description="Estimated spoken duration in seconds (target 55 to 60)."
    )

    def segment_list(self) -> list[tuple[str, str]]:
        return [
            ("HOOK", self.hook.strip()),
            ("CORE CONCEPT", self.core_concept.strip()),
            ("CODE EXAMPLE", self.code_walkthrough.strip()),
            ("PRO TIP", self.pro_tip.strip()),
            ("FOLLOW", self.cta.strip()),
        ]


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
    script.core_concept = _clean_spoken(script.core_concept)
    script.code_walkthrough = _clean_spoken(script.code_walkthrough)
    script.pro_tip = _clean_spoken(script.pro_tip)
    script.cta = _clean_spoken(script.cta)

    # Guarantee full_script matches the ordered spoken segments
    script.full_script = " ".join(
        part
        for part in (
            script.hook,
            script.core_concept,
            script.code_walkthrough,
            script.pro_tip,
            script.cta,
        )
        if part
    )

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
    script.estimated_seconds = max(35, min(65, round(word_count / 1.75)))
    return script


def build_prompt(topic: Topic) -> str:
    return f"""Convert the following Java interview note from module "{topic.module_title}" ({topic.source_file}) into a crisp 60-second vertical video script and SEO package.

Target timing & word budget (total MUST be 95-105 spoken words for ~52-59s at -5% voiceover rate):
- Hook (0-6s, ~12 words)
- Core Concept (6-20s, ~25 words)
- Code Walkthrough (20-42s, ~35 words)
- Pro Interview Tip (42-52s, ~18 words)
- CTA (52-60s, ~10 words)

Code display rules:
- Provide a clean, readable Java snippet (even if the note is conceptual, write a tiny illustrative Java snippet showing the concept or annotation in action).
- Max 16 lines and max 50 characters per line so nothing wraps on a 1080x1920 vertical phone screen.
- Pick 1-4 `highlight_lines` (1-based indices) pointing to the most important lines.

SOURCE NOTE:
{topic.raw_excerpt}
"""


def generate_script(
    topic: Topic,
    api_key: str | None = None,
    model: str | None = None,
    max_retries: int = 3,
) -> VideoScript:
    """Call Gemini Interactions API with structured JSON output to create a VideoScript."""
    resolved_key = api_key or os.getenv("GEMINI_API_KEY")
    if not resolved_key:
        raise EnvironmentError(
            "GEMINI_API_KEY is not set. Add it to automation/.env or GitHub Secrets."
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
    prompt = build_prompt(topic)
    schema: dict[str, Any] = VideoScript.model_json_schema()

    last_error: Exception | None = None
    for candidate_model in model_chain:
        for attempt in range(1, max_retries + 1):
            try:
                logger.info(
                    "Generating script via Gemini model=%s (attempt %d/%d) for topic=%s",
                    candidate_model,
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
                    "Script ready (%s): %d words (~%ds), code=%d lines, title=%r",
                    candidate_model,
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
                # Fail over immediately to next model on 503 / high-demand spikes
                if "503" in msg or "service_unavailable" in msg.lower() or "high demand" in msg.lower():
                    logger.info("Switching immediately to next fallback model...")
                    break
                if attempt < max_retries:
                    time.sleep(2 ** attempt)

    raise RuntimeError(f"Failed to generate script across models {model_chain}: {last_error}") from last_error


def format_seo_text(script: VideoScript, topic: Topic) -> str:
    """Create a human-readable SEO metadata file saved during dry runs and live runs."""
    hashtags_line = " ".join(script.hashtags)
    yt_desc = script.youtube_description.strip()
    if hashtags_line and "#" not in yt_desc:
        yt_desc = f"{yt_desc}\n\n{hashtags_line}"

    ig_cap = script.instagram_caption.strip()
    if hashtags_line and "#" not in ig_cap:
        ig_cap = f"{ig_cap}\n\n{hashtags_line}"

    return "\n".join(
        [
            f"TOPIC ID: {topic.topic_id}",
            f"SOURCE FILE: {topic.source_file}",
            f"MODULE: {topic.module_title}",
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
            f"[0-6s HOOK] {script.hook}",
            f"[6-20s CORE CONCEPT] {script.core_concept}",
            f"[20-42s CODE] {script.code_walkthrough}",
            f"[42-52s PRO TIP] {script.pro_tip}",
            f"[52-60s CTA] {script.cta}",
            "",
            "=" * 70,
            f"CODE SNIPPET ({script.code_filename}) | Highlight lines: {script.highlight_lines}",
            "=" * 70,
            script.code_snippet,
            "",
        ]
    )
