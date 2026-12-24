"""Plan and track 4-5 part Horror Cartoon Story Series arcs via Gemini structured output."""

from __future__ import annotations

import json
import logging
import os
import re
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Literal

from google import genai
from pydantic import BaseModel, Field

logger = logging.getLogger(__name__)

HORROR_DIR = Path(__file__).resolve().parent
DEFAULT_STATE_FILE = HORROR_DIR / "published_stories.json"
DEFAULT_MODEL = "gemini-4-hydrogen"
FALLBACK_MODELS = ("gemini-3.5-flash-lite", "gemini-3.1-flash-lite")

DEFAULT_THEMES_HI = [
    "रात 2:14 बजे की आखिरी लोकल ट्रेन (Aakhri Local Train at 2:14 AM - empty Mumbai/Delhi metro coach with a silent passenger)",
    "फ्लैट नंबर 404 का पुराना आईना (Apartment 404 Antique Mirror - reflection moves 2 seconds late)",
    "नाइट गार्ड के 5 खौफनाक नियम (Night Guard's 5 Rules at an old museum after midnight)",
    "सुने हाईवे पर सफेद साड़ी वाली औरत (NH-48 Foggy Highway Ghost asking for a lift at 3 AM)",
    "लिफ्ट का गायब 13वां बटन (Office Tower Lift that stops at Basement -3 when you're alone)",
    "हवेली का बंद तहखाना (Old Haveli Locked Basement where footsteps come from below the floor)",
]

DEFAULT_THEMES_EN = [
    "The Last Train at 2:14 AM (abandoned metro station)",
    "The Mirror in Apartment 4B (antique mirror that copies you differently)",
    "The Night Guard's CCTV Rulebook (museum with 5 strict rules)",
    "The Whispering Banyan Tree (foggy highway village legend)",
    "The Elevator Without a 13th Button (office tower after midnight)",
    "The Toymaker's Basement (porcelain dolls that move when lights blink)",
]


class SceneBeat(BaseModel):
    scene_number: int = Field(description="1-based scene index (1 to 5).")
    narration: str = Field(description="Spoken narration for this scene (14-24 words, suspenseful, no markdown/emojis).")
    image_prompt: str = Field(
        description="Detailed visual prompt for a 9:16 dark cartoon/anime horror illustration matching the series character bible."
    )
    mood: str = Field(description="One word mood: eerie, tense, chase, twist, or dread.")
    voice_gender: Literal["male", "female"] = Field(
        default="male",
        description="Narrator voice for this beat: 'male' or 'female' (mix both across scenes for spooky dual narration).",
    )


class StoryPart(BaseModel):
    part_number: int = Field(description="1-based part number (1 to N).")
    part_title: str = Field(description="Short punchy episode title (3-6 words).")
    hook_line: str = Field(description="Opening 0-5s suspense hook line.")
    scenes: list[SceneBeat] = Field(description="4 to 5 visual scenes totaling 75-105 spoken words (~45-58s).")
    cliffhanger_cta: str = Field(
        description="Ending cliffhanger + CTA asking viewers to follow for the next part (or comment on the twist in final part)."
    )
    youtube_title: str = Field(description="SEO Shorts title <= 100 chars including Part X/Y and #shorts.")
    youtube_description: str = Field(description="Suspenseful summary + hashtags.")
    instagram_caption: str = Field(description="Engaging Reels caption + hashtags.")
    hashtags: list[str] = Field(description="10-12 horror/animation/storytelling hashtags starting with '#'.")


class HorrorSeriesArc(BaseModel):
    series_id: str = Field(description="Short kebab-case slug, e.g. 'last-train-214am'.")
    series_title: str = Field(description="Catchy series title, e.g. 'The Last Train at 2:14 AM'.")
    art_style: str = Field(
        description="Consistent cartoon style prompt prefix, e.g. 'Dark 2D gothic anime illustration, moody teal and crimson lighting, clean ink lines'."
    )
    character_bible: str = Field(
        description="Visual description of main character(s) & setting so every part looks consistent."
    )
    total_parts: int = Field(description="Total parts in this series (4 or 5).")
    parts: list[StoryPart] = Field(description="Ordered list of all parts from 1 to total_parts.")


def load_state(state_file: Path = DEFAULT_STATE_FILE) -> dict:
    if not state_file.exists():
        return {"schema_version": 1, "active_series": None, "completed_series": []}
    return json.loads(state_file.read_text(encoding="utf-8"))


def save_state(state: dict, state_file: Path = DEFAULT_STATE_FILE) -> None:
    state_file.parent.mkdir(parents=True, exist_ok=True)
    tmp = state_file.with_suffix(".tmp")
    tmp.write_text(json.dumps(state, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    os.replace(tmp, state_file)


def _clean_spoken(text: str) -> str:
    return re.sub(r"\s+", " ", re.sub(r"[`*_#]+", "", text)).strip()


def _generate_series_arc(
    theme: str | None = None,
    total_parts: int = 4,
    completed_titles: list[str] | None = None,
    language: str = "hi",
) -> HorrorSeriesArc:
    api_key = os.getenv("GEMINI_API_KEY")
    if not api_key:
        raise EnvironmentError("GEMINI_API_KEY is not set.")

    total_parts = max(4, min(5, total_parts))
    lang = (language or os.getenv("HORROR_LANGUAGE", "hi")).strip().lower()
    themes = DEFAULT_THEMES_HI if lang.startswith("hi") else DEFAULT_THEMES_EN
    resolved_theme = theme or themes[len(completed_titles or []) % len(themes)]
    avoid = ", ".join(completed_titles or []) or "none"

    primary = os.getenv("GEMINI_MODEL") or DEFAULT_MODEL
    if primary.startswith("gemini-2.5"):
        primary = DEFAULT_MODEL
    chain = []
    for m in (primary, *FALLBACK_MODELS):
        if m not in chain:
            chain.append(m)

    client = genai.Client(api_key=api_key, http_options={"timeout": 90_000, "retry_options": {"attempts": 1}})
    if lang.startswith("hi"):
        lang_rules = f"""- LANGUAGE: Write `series_title`, `part_title`, `hook_line`, `scenes[].narration`, and `cliffhanger_cta` in **chilling, natural conversational HINDI (Devanagari script, e.g., "रात के ठीक दो बजकर चौदह मिनट पर...")**. Make it sound like a gripping viral Hindi horror podcast/reel — short punchy sentences, eerie atmosphere, creepy details, and shocking twists!
- `youtube_title`: Punchy Hindi/Hinglish title <= 100 chars including `Part X/{total_parts}`, `#shorts`, and `#hindishorts`.
- `youtube_description` & `instagram_caption`: Engaging Hindi/Hinglish hook + hashtags (`#hindishorts`, `#horrorstories`, `#bhoot`, `#kahani`, `#daravnikahani`, `#shorts`).
- `image_prompt` and `art_style` / `character_bible`: Write these in ENGLISH so image generation models understand them cleanly."""
    else:
        lang_rules = f"""- LANGUAGE: Write narration, titles, and captions in chilling conversational English.
- Every `youtube_title` MUST be under 100 chars, include `Part X/{total_parts}`, and include `#shorts`."""

    prompt = f"""Create a gripping, original {total_parts}-part HORROR CARTOON STORY SERIES for YouTube Shorts and Instagram Reels.

Theme / Premise: {resolved_theme}
Already used series (DO NOT repeat): {avoid}

Rules:
{lang_rules}
- Each part MUST be 45-58 seconds (~75-100 spoken words across `hook_line` + `scenes` + `cliffhanger_cta`).
- Make every part genuinely suspenseful and intriguing: concrete creepy rules, sensory details (cold breath, ticking clock, whispering voice behind you, sudden silence), and unexpected twists!
- Parts 1 to {total_parts - 1} MUST end on a sharp cliffhanger asking viewers to follow/subscribe for the next part.
- Part {total_parts} MUST deliver a chilling twist ending & conclusion!
- Keep it PG-13 / YouTube-safe spooky suspense (psychological horror, ghosts, eerie rules, creepy shadows — NO graphic gore or self-harm).
- Every scene needs a vivid `image_prompt` matching the consistent `art_style` and `character_bible`.
- Mix `voice_gender` between `"male"` and `"female"` across scenes (e.g., deep male narrator for dread/action, eerie female voice for whispers, warnings, or ghostly moments).
"""
    schema: dict[str, Any] = HorrorSeriesArc.model_json_schema()
    last_err: Exception | None = None
    for model in chain:
        for attempt in range(1, 3):
            try:
                logger.info("Generating %d-part horror series arc via model=%s (theme=%s)", total_parts, model, resolved_theme)
                resp = client.interactions.create(
                    model=model,
                    input=prompt,
                    response_format={"type": "text", "mime_type": "application/json", "schema": schema},
                )
                if not resp.output_text:
                    raise ValueError("Empty Gemini output_text")
                arc = HorrorSeriesArc.model_validate_json(resp.output_text)
                arc.total_parts = len(arc.parts)
                for p in arc.parts:
                    p.hook_line = _clean_spoken(p.hook_line)
                    p.cliffhanger_cta = _clean_spoken(p.cliffhanger_cta)
                    for sc in p.scenes:
                        sc.narration = _clean_spoken(sc.narration)
                    title = p.youtube_title.strip()
                    if "#shorts" not in title.lower():
                        title = f"{title} #shorts"
                    if len(title) > 100:
                        base = re.sub(r"\s*#shorts\b", "", title, flags=re.IGNORECASE).strip()
                        title = base[:91].rstrip(" :-|") + " #shorts"
                    p.youtube_title = title
                return arc
            except Exception as exc:
                last_err = exc
                msg = str(exc).lower()
                logger.warning("Horror arc generation failed (%s): %s", model, str(exc)[:200])
                if "503" in msg or "service_unavailable" in msg or "high demand" in msg:
                    break
                time.sleep(2)
    raise RuntimeError(f"Failed generating horror series arc: {last_err}")


def get_next_part(
    state_file: Path = DEFAULT_STATE_FILE,
    theme: str | None = None,
    total_parts: int = 4,
    persist_new_arc: bool = True,
    language: str = "hi",
) -> tuple[HorrorSeriesArc, StoryPart]:
    """Return the active series + next unpublished part (creating a new 4-5 part arc if needed)."""
    state = load_state(state_file)
    active = state.get("active_series")

    if active and active.get("arc"):
        arc = HorrorSeriesArc.model_validate(active["arc"])
        published_nums = set(active.get("published_parts", []))
        for part in arc.parts:
            if part.part_number not in published_nums:
                return arc, part

    # Start a brand-new 4-5 part series
    completed_titles = [c.get("series_title", "") for c in state.get("completed_series", [])]
    arc = _generate_series_arc(
        theme=theme,
        total_parts=total_parts,
        completed_titles=completed_titles,
        language=language,
    )
    if persist_new_arc:
        state["active_series"] = {
            "arc": arc.model_dump(),
            "published_parts": [],
            "published_videos": [],
            "started_at": datetime.now(timezone.utc).isoformat(),
        }
        save_state(state, state_file)
    return arc, arc.parts[0]


def mark_part_published(
    arc: HorrorSeriesArc,
    part: StoryPart,
    youtube_video_id: str | None = None,
    instagram_media_id: str | None = None,
    state_file: Path = DEFAULT_STATE_FILE,
) -> None:
    state = load_state(state_file)
    active = state.get("active_series") or {
        "arc": arc.model_dump(),
        "published_parts": [],
        "published_videos": [],
        "started_at": datetime.now(timezone.utc).isoformat(),
    }
    if part.part_number not in active["published_parts"]:
        active["published_parts"].append(part.part_number)
    active["published_videos"].append({
        "part_number": part.part_number,
        "part_title": part.part_title,
        "youtube_video_id": youtube_video_id,
        "instagram_media_id": instagram_media_id,
        "published_at": datetime.now(timezone.utc).isoformat(),
    })

    if len(active["published_parts"]) >= arc.total_parts:
        state.setdefault("completed_series", []).append({
            "series_id": arc.series_id,
            "series_title": arc.series_title,
            "total_parts": arc.total_parts,
            "videos": active["published_videos"],
            "completed_at": datetime.now(timezone.utc).isoformat(),
        })
        state["active_series"] = None
    else:
        state["active_series"] = active

    save_state(state, state_file)
