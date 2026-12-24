"""Generate 9:16 scene-matched animated cartoon horror visuals (Nano Banana or Gemini SVG + Playwright)."""

from __future__ import annotations

import base64
import logging
import os
import re
from pathlib import Path

from google import genai
from google.genai import types
from playwright.sync_api import sync_playwright
from pydantic import BaseModel, Field

from horror_series.story_planner import HorrorSeriesArc, SceneBeat, StoryPart

logger = logging.getLogger(__name__)

IMAGE_MODEL = "gemini-nano-banana-2.1"
SVG_MODELS = ("gemini-3.5-flash-lite", "gemini-3.1-flash-lite", "gemini-4-hydrogen")

MOOD_PALETTES = {
    "eerie": ("#090B16", "#1E1B4B", "#38BDF8", "#64748B"),
    "tense": ("#140A12", "#3B0764", "#F59E0B", "#94A3B8"),
    "chase": ("#19080B", "#7F1D1D", "#FB7185", "#FCA5A5"),
    "twist": ("#0B1215", "#134E4A", "#2DD4BF", "#FDE047"),
    "dread": ("#08080C", "#1F2937", "#EF4444", "#9CA3AF"),
}


class SceneSvgItem(BaseModel):
    scene_number: int = Field(description="1-based scene number matching the input scene.")
    svg_markup: str = Field(
        description="Complete valid <svg viewBox='0 0 1080 1920' xmlns='http://www.w3.org/2000/svg'>...</svg> dark 2D cartoon illustration."
    )


class EpisodeSvgDeck(BaseModel):
    scenes: list[SceneSvgItem]


def _try_nano_banana(prompt: str, dest: Path, api_key: str) -> bool:
    """Attempt real 9:16 cartoon illustration via Gemini Nano Banana (paid tier)."""
    try:
        client = genai.Client(
            api_key=api_key,
            http_options={
                "timeout": 45_000,
                "api_version": "v1beta",
                "retry_options": types.HttpRetryOptions(attempts=1),
            },
        )
        resp = client.interactions.create(
            model=IMAGE_MODEL,
            input=prompt,
            response_modalities=["image"],
            response_format={"type": "image", "aspect_ratio": "9:16", "image_size": "1K"},
        )
        if resp.output_image and resp.output_image.data:
            dest.write_bytes(base64.b64decode(resp.output_image.data))
            return True
    except Exception as exc:
        logger.info("Nano Banana unavailable (%s); using Gemini animated SVG cartoon renderer.", str(exc)[:140])
    return False


def _sanitize_svg(raw: str) -> str | None:
    """Ensure Gemini output is a clean, safe <svg viewBox="0 0 1080 1920">...</svg>."""
    if not raw:
        return None
    cleaned = re.sub(r"<script[\s\S]*?</script>", "", raw, flags=re.IGNORECASE)
    cleaned = re.sub(r"\son\w+\s*=\s*(['\"]).*?\1", "", cleaned, flags=re.IGNORECASE)
    m = re.search(r"<svg\b[\s\S]*</svg>", cleaned, flags=re.IGNORECASE)
    if not m:
        return None
    svg = m.group(0)
    if "viewBox" not in svg:
        svg = re.sub(r"<svg\b", '<svg viewBox="0 0 1080 1920"', svg, count=1, flags=re.IGNORECASE)
    return svg


def _generate_gemini_animated_svgs(
    arc: HorrorSeriesArc,
    part: StoryPart,
    api_key: str,
) -> dict[int, str]:
    """Generate custom animated 2D cartoon SVGs tailored to each scene's exact story beat."""
    if not api_key:
        return {}

    scenes_desc = "\n".join(
        f"- Scene {sc.scene_number} (mood={sc.mood}):\n"
        f"  Narration: {sc.narration}\n"
        f"  Visual: {sc.image_prompt}"
        for sc in part.scenes
    )
    prompt = f"""You are a 2D horror cartoon illustrator. Draw ONE rich, atmospheric, layered <svg viewBox="0 0 1080 1920" xmlns="http://www.w3.org/2000/svg"> illustration for EACH scene below so the viewer literally sees what the narrator is describing!

Series: {arc.series_title}
Art Style: {arc.art_style}
Character / Setting Bible: {arc.character_bible}

Scenes to illustrate:
{scenes_desc}

Strict SVG Art & Animation Rules:
1. Every `svg_markup` MUST be a complete `<svg viewBox="0 0 1080 1920" xmlns="http://www.w3.org/2000/svg">...</svg>` with `<defs>` gradients/glows and layered foreground, midground, and background elements in the safe middle zone (y=260 to y=1560).
2. Draw the ACTUAL objects, characters, and setting described in each scene (e.g., metro train coach & seats & window reflection, digital clock `2:14`, lonely highway & headlights & figure in white saree, antique mirror & cracking glass & grinning shadow, elevator doors & `13` button, creepy haveli doorway, etc.).
3. Add these exact CSS classes to `<g>` elements for smooth frame-synced animation in the video:
   - `class="anim-approach"` on the ghost/monster/shadow or focal subject so it creeps closer.
   - `class="anim-flicker"` on ceiling bulbs, headlights, neon signs, or lightning glow.
   - `class="anim-scroll-x"` on passing background lights, train tracks, clouds, or mist.
   - `class="anim-sway"` on hanging lamps, curtains, trees, or pendulums.
   - `class="anim-blink"` on glowing eyes.
   - `class="anim-shake"` on vibrating train coach, rattling door, or trembling figure.
4. Use rich dark horror colors (deep navy/charcoal/crimson/teal/amber highlights, strong silhouettes, dramatic lighting). Do NOT put subtitle sentences or debug text inside the SVG (only natural prop details like `2:14` on a clock or `13` on a lift panel).
"""
    schema = EpisodeSvgDeck.model_json_schema()
    client = genai.Client(
        api_key=api_key,
        http_options={"timeout": 90_000, "retry_options": types.HttpRetryOptions(attempts=1)},
    )
    for model in SVG_MODELS:
        try:
            logger.info("Generating %d scene-matched cartoon SVGs via %s...", len(part.scenes), model)
            resp = client.interactions.create(
                model=model,
                input=prompt,
                response_format={"type": "text", "mime_type": "application/json", "schema": schema},
            )
            if not resp.output_text:
                continue
            deck = EpisodeSvgDeck.model_validate_json(resp.output_text)
            out: dict[int, str] = {}
            for item in deck.scenes:
                svg = _sanitize_svg(item.svg_markup)
                if svg:
                    out[item.scene_number] = svg
            if out:
                logger.info("Generated %d/%d custom animated cartoon SVGs.", len(out), len(part.scenes))
                return out
        except Exception as exc:
            logger.warning("Gemini SVG generation failed (%s): %s", model, str(exc)[:140])
    return {}


def _fallback_comic_svg(scene: SceneBeat) -> str:
    bg, mid, accent, mist = MOOD_PALETTES.get(scene.mood.lower(), MOOD_PALETTES["eerie"])
    eye_y = 690 + (scene.scene_number * 22) % 70
    fig_x = 540 + ((scene.scene_number % 3) - 1) * 95
    moon_x = 770 if scene.scene_number % 2 == 0 else 290
    bolt_x = 280 if scene.scene_number % 2 == 0 else 730
    variant = (scene.scene_number - 1) % 4

    if variant == 0:
        backdrop = f"""
      <path d="M120 1920 L120 760 Q540 340 960 760 L960 1920 Z" fill="#04050A" opacity="0.72" />
      <path d="M260 1920 L260 880 Q540 540 820 880 L820 1920 Z" fill="{bg}" opacity="0.88" />"""
    elif variant == 1:
        backdrop = f"""
      <path d="M0 1920 L0 1050 L160 1050 L240 820 L420 820 L540 620 L660 820 L840 820 L920 1050 L1080 1050 L1080 1920 Z" fill="#040509" opacity="0.94" />
      <rect x="330" y="920" width="85" height="140" rx="8" fill="{accent}" opacity="0.28" class="anim-flicker" />"""
    elif variant == 2:
        backdrop = """
      <path d="M0 1920 L0 1160 L150 980 L230 1180 L380 860 L490 1190 L660 920 L810 1170 L950 950 L1080 1140 L1080 1920 Z" fill="#040509" opacity="0.94" />"""
    else:
        backdrop = f"""
      <rect x="210" y="420" width="660" height="1140" rx="28" fill="#04050A" stroke="{accent}" stroke-width="4" stroke-opacity="0.45" />
      <polyline points="260,460 470,740 410,980 620,1260 540,1520" fill="none" stroke="{accent}" stroke-width="3" opacity="0.45" />"""

    return f"""<svg viewBox="0 0 1080 1920" xmlns="http://www.w3.org/2000/svg">
  <defs>
    <radialGradient id="sky{scene.scene_number}" cx="50%" cy="24%" r="65%">
      <stop offset="0%" stop-color="{mid}" />
      <stop offset="100%" stop-color="{bg}" />
    </radialGradient>
  </defs>
  <rect width="1080" height="1920" fill="url(#sky{scene.scene_number})" />
  <circle cx="{moon_x}" cy="440" r="155" fill="{accent}" opacity="0.18" class="anim-flicker" />
  <circle cx="{moon_x}" cy="440" r="98" fill="#F8FAFC" opacity="0.14" />
  {backdrop}
  <g class="anim-scroll-x">
    <ellipse cx="540" cy="1180" rx="700" ry="110" fill="{mist}" opacity="0.13" />
    <ellipse cx="400" cy="1340" rx="640" ry="90" fill="{mist}" opacity="0.10" />
  </g>
  <g class="anim-approach">
    <ellipse cx="{fig_x}" cy="1110" rx="88" ry="265" fill="#030407" />
    <circle cx="{fig_x}" cy="{eye_y}" r="72" fill="#030407" />
    <g class="anim-blink">
      <ellipse cx="{fig_x - 25}" cy="{eye_y}" rx="12" ry="6" fill="{accent}" />
      <ellipse cx="{fig_x + 25}" cy="{eye_y}" rx="12" ry="6" fill="{accent}" />
    </g>
  </g>
  <polyline class="anim-flicker" points="{bolt_x},260 {bolt_x - 60},480 {bolt_x - 5},500 {bolt_x - 90},780" fill="none" stroke="{accent}" stroke-width="4" opacity="0.38" />
</svg>"""


def _wrap_svg_html(svg_markup: str) -> str:
    return f"""<!DOCTYPE html>
<html>
<head><meta charset="utf-8" />
<style>
  * {{ box-sizing: border-box; margin: 0; padding: 0; }}
  html, body {{ width: 1080px; height: 1920px; overflow: hidden; background: #050408; }}
  svg {{ width: 1080px; height: 1920px; display: block; }}
</style>
</head>
<body>{svg_markup}</body>
</html>"""


def render_story_scenes(arc: HorrorSeriesArc, part: StoryPart, output_dir: Path) -> list[Path]:
    """Generate 9:16 cartoon scene images + animated SVG layers for every scene."""
    output_dir.mkdir(parents=True, exist_ok=True)
    api_key = os.getenv("GEMINI_API_KEY", "")
    enable_ai_images = os.getenv("HORROR_USE_NANO_BANANA", "auto").lower() != "false"

    image_paths: list[Path] = []
    ai_available = bool(api_key) and enable_ai_images
    svg_deck: dict[int, str] | None = None

    with sync_playwright() as p:
        browser = None
        page = None
        try:
            for scene in part.scenes:
                dest = output_dir / f"scene_{scene.scene_number:02d}.jpg"
                svg_dest = output_dir / f"scene_{scene.scene_number:02d}.svg"
                full_prompt = (
                    f"{arc.art_style}. {arc.character_bible}. "
                    f"Scene {scene.scene_number}: {scene.image_prompt}. "
                    f"Mood: {scene.mood}. Vertical 9:16 cartoon horror panel, no text."
                )
                if ai_available:
                    if _try_nano_banana(full_prompt, dest, api_key):
                        image_paths.append(dest)
                        continue
                    ai_available = False

                if svg_deck is None:
                    svg_deck = _generate_gemini_animated_svgs(arc, part, api_key)

                svg_markup = svg_deck.get(scene.scene_number) or _fallback_comic_svg(scene)
                svg_dest.write_text(svg_markup, encoding="utf-8")

                if page is None:
                    browser = p.chromium.launch(headless=True)
                    page = browser.new_page(viewport={"width": 1080, "height": 1920}, device_scale_factor=1)
                page.set_content(_wrap_svg_html(svg_markup), wait_until="load")
                page.screenshot(path=str(dest), type="jpeg", quality=92)
                image_paths.append(dest)
        finally:
            if browser is not None:
                browser.close()

    return image_paths
