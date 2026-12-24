"""Generate 9:16 spooky cartoon scene images via Nano Banana (with Playwright SVG comic fallback)."""

from __future__ import annotations

import base64
import html
import logging
import os
from pathlib import Path

from google import genai
from google.genai import types
from playwright.sync_api import sync_playwright

from horror_series.story_planner import HorrorSeriesArc, SceneBeat, StoryPart

logger = logging.getLogger(__name__)

IMAGE_MODEL = "gemini-nano-banana-2.1"

MOOD_PALETTES = {
    "eerie": ("#090B16", "#1E1B4B", "#38BDF8", "#64748B"),
    "tense": ("#140A12", "#3B0764", "#F59E0B", "#94A3B8"),
    "chase": ("#19080B", "#7F1D1D", "#FB7185", "#FCA5A5"),
    "twist": ("#0B1215", "#134E4A", "#2DD4BF", "#FDE047"),
    "dread": ("#08080C", "#1F2937", "#EF4444", "#9CA3AF"),
}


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
        logger.info("Nano Banana unavailable (%s); using Playwright comic-panel renderer.", str(exc)[:140])
    return False


def _fallback_comic_svg_html(arc: HorrorSeriesArc, part: StoryPart, scene: SceneBeat) -> str:
    bg, mid, accent, mist = MOOD_PALETTES.get(scene.mood.lower(), MOOD_PALETTES["eerie"])
    eye_y = 670 + (scene.scene_number * 22) % 80
    fig_x = 540 + ((scene.scene_number % 3) - 1) * 90
    moon_x = 760 if scene.scene_number % 2 == 0 else 280
    bolt_x = 290 if scene.scene_number % 2 == 0 else 720

    return f"""<!DOCTYPE html>
<html>
<head><meta charset="utf-8" />
<style>
  * {{ box-sizing: border-box; margin: 0; padding: 0; }}
  html, body {{ width: 1080px; height: 1920px; overflow: hidden; background: {bg}; font-family: "Inter", "Segoe UI", sans-serif; }}
  .canvas {{
    position: relative; width: 1080px; height: 1920px;
    background: radial-gradient(circle at {moon_x}px 420px, {mid}, {bg} 66%);
  }}
  svg.art {{ position: absolute; inset: 0; width: 1080px; height: 1920px; }}
  .grain {{
    position: absolute; inset: 0;
    background-image: radial-gradient(rgba(255,255,255,0.04) 1px, transparent 1px);
    background-size: 6px 6px;
  }}
</style>
</head>
<body>
  <div class="canvas">
    <svg class="art" viewBox="0 0 1080 1920" xmlns="http://www.w3.org/2000/svg">
      <!-- Eerie Moon -->
      <circle cx="{moon_x}" cy="440" r="155" fill="{accent}" opacity="0.16" />
      <circle cx="{moon_x}" cy="440" r="98" fill="#F8FAFC" opacity="0.13" />
      <!-- Fog bands -->
      <ellipse cx="540" cy="1180" rx="700" ry="110" fill="{mist}" opacity="0.12" />
      <ellipse cx="400" cy="1340" rx="640" ry="90" fill="{mist}" opacity="0.10" />
      <!-- Gothic skyline / trees silhouette -->
      <path d="M0 1920 L0 1120 L140 1060 L210 1160 L340 940 L460 1140 L620 980 L760 1180 L890 990 L1080 1110 L1080 1920 Z"
            fill="#05060B" opacity="0.92" />
      <!-- Shadow figure silhouette -->
      <ellipse cx="{fig_x}" cy="1090" rx="88" ry="265" fill="#030407" />
      <circle cx="{fig_x}" cy="{eye_y}" r="72" fill="#030407" />
      <!-- Glowing cartoon eyes -->
      <ellipse cx="{fig_x - 25}" cy="{eye_y}" rx="12" ry="6" fill="{accent}" />
      <ellipse cx="{fig_x + 25}" cy="{eye_y}" rx="12" ry="6" fill="{accent}" />
      <!-- Subtle lightning crack -->
      <polyline points="{bolt_x},260 {bolt_x - 60},480 {bolt_x - 5},500 {bolt_x - 90},780" fill="none" stroke="{accent}" stroke-width="4" opacity="0.38" />
    </svg>
    <div class="grain"></div>
  </div>
</body>
</html>"""


def render_story_scenes(arc: HorrorSeriesArc, part: StoryPart, output_dir: Path) -> list[Path]:
    """Generate 9:16 cartoon scene images for every scene in the story part."""
    output_dir.mkdir(parents=True, exist_ok=True)
    api_key = os.getenv("GEMINI_API_KEY", "")
    enable_ai_images = os.getenv("HORROR_USE_NANO_BANANA", "auto").lower() != "false"

    image_paths: list[Path] = []
    ai_available = bool(api_key) and enable_ai_images

    with sync_playwright() as p:
        browser = None
        page = None
        try:
            for scene in part.scenes:
                dest = output_dir / f"scene_{scene.scene_number:02d}.jpg"
                full_prompt = (
                    f"{arc.art_style}. {arc.character_bible}. "
                    f"Scene {scene.scene_number}: {scene.image_prompt}. "
                    f"Mood: {scene.mood}. Vertical 9:16 cartoon horror panel, no text."
                )
                if ai_available:
                    if _try_nano_banana(full_prompt, dest, api_key):
                        image_paths.append(dest)
                        continue
                    # Disable repeated paid calls once free-tier/quota rejects first image
                    ai_available = False

                if page is None:
                    browser = p.chromium.launch(headless=True)
                    page = browser.new_page(viewport={"width": 1080, "height": 1920}, device_scale_factor=1)
                page.set_content(_fallback_comic_svg_html(arc, part, scene), wait_until="load")
                page.screenshot(path=str(dest), type="jpeg", quality=92)
                image_paths.append(dest)
        finally:
            if browser is not None:
                browser.close()

    return image_paths
