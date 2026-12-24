"""Render 1080x1920 Horror Cartoon Series thumbnail cover JPG via Playwright."""

from __future__ import annotations

import base64
import html
from pathlib import Path

from playwright.sync_api import sync_playwright

from horror_series.story_planner import HorrorSeriesArc, StoryPart


def generate_horror_cover(
    arc: HorrorSeriesArc,
    part: StoryPart,
    bg_scene_path: Path,
    output_path: Path,
    channel_handle: str = "@dev.vibecoder-ai",
    language: str = "hi",
) -> Path:
    output_path.parent.mkdir(parents=True, exist_ok=True)
    b64_bg = base64.b64encode(bg_scene_path.read_bytes()).decode("ascii")

    is_hi = (language or "hi").strip().lower().startswith("hi")
    pill = html.escape(f"{'HINDI HORROR' if is_hi else 'HORROR SERIES'} • PART {part.part_number}/{arc.total_parts}")
    footer_tag = "HINDI HORROR STORY" if is_hi else "HORROR CARTOON"
    series_title = html.escape(arc.series_title)
    ep_title = html.escape(part.part_title)
    hook = html.escape(part.hook_line[:95])
    handle = html.escape(channel_handle)

    cover_html = f"""<!DOCTYPE html>
<html>
<head><meta charset="utf-8" />
<link rel="preconnect" href="https://fonts.googleapis.com" />
<link rel="preconnect" href="https://fonts.gstatic.com" crossorigin />
<link href="https://fonts.googleapis.com/css2?family=Noto+Sans+Devanagari:wght@600;800;900&display=swap" rel="stylesheet" />
<style>
  * {{ box-sizing: border-box; margin: 0; padding: 0; }}
  html, body {{ width: 1080px; height: 1920px; overflow: hidden; background: #07050A; color: #FFF; font-family: "Noto Sans Devanagari", "Nirmala UI", "Inter", "Segoe UI", sans-serif; }}
  .canvas {{ position: relative; width: 1080px; height: 1920px; display: flex; flex-direction: column; justify-content: space-between; padding: 86px 72px; }}
  .bg {{ position: absolute; inset: 0; width: 1080px; height: 1920px; object-fit: cover; opacity: 0.45; filter: blur(2px) contrast(1.15); }}
  .vignette {{ position: absolute; inset: 0; background: radial-gradient(circle at 50% 42%, rgba(20,5,12,0.35), rgba(5,3,8,0.94) 80%); }}
  .border {{ position: absolute; inset: 28px; border-radius: 34px; border: 2px solid rgba(239, 68, 68, 0.55); box-shadow: inset 0 0 90px rgba(239, 68, 68, 0.22); }}
  .top {{ position: relative; z-index: 2; display: flex; justify-content: space-between; align-items: center; }}
  .pill {{ padding: 16px 32px; border-radius: 999px; background: linear-gradient(135deg, #DC2626, #F97316); color: #FFF; font-size: 27px; font-weight: 900; letter-spacing: 2px; box-shadow: 0 12px 36px rgba(220, 38, 38, 0.5); }}
  .hero {{ position: relative; z-index: 2; display: flex; flex-direction: column; gap: 28px; margin-top: -120px; }}
  .series {{ font-size: 30px; font-weight: 800; letter-spacing: 3px; color: #FCA5A5; text-transform: uppercase; }}
  .title {{ font-size: 94px; font-weight: 900; line-height: 1.05; letter-spacing: -2px; text-shadow: 0 16px 48px rgba(0,0,0,0.85); }}
  .hook {{ font-size: 36px; font-weight: 600; color: #E2E8F0; line-height: 1.35; }}
  .footer {{ position: relative; z-index: 2; display: flex; justify-content: space-between; padding-top: 26px; border-top: 1px solid rgba(255,255,255,0.18); font-size: 25px; font-weight: 800; color: #94A3B8; letter-spacing: 2px; }}
</style>
</head>
<body>
  <div class="canvas">
    <img class="bg" src="data:image/jpeg;base64,{b64_bg}" />
    <div class="vignette"></div>
    <div class="border"></div>
    <div class="top"><div class="pill">{pill}</div></div>
    <div class="hero">
      <div class="series">{series_title}</div>
      <h1 class="title">{ep_title}</h1>
      <p class="hook">{hook}</p>
    </div>
    <div class="footer"><span>{handle}</span><span style="color:#F87171;">{footer_tag}</span></div>
  </div>
</body>
</html>"""

    with sync_playwright() as p:
        b = p.chromium.launch(headless=True)
        try:
            page = b.new_page(viewport={"width": 1080, "height": 1920}, device_scale_factor=1)
            try:
                page.set_content(cover_html, wait_until="networkidle", timeout=15_000)
            except Exception:
                page.set_content(cover_html, wait_until="load")
            page.screenshot(path=str(output_path), type="jpeg", quality=94)
        finally:
            b.close()
    return output_path
