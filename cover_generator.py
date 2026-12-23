"""Render a 1080x1920 high-contrast cover JPG thumbnail via Playwright + Pygments."""

from __future__ import annotations

import html
import logging
import os
from pathlib import Path

from playwright.sync_api import sync_playwright
from pygments import highlight
from pygments.formatters import HtmlFormatter
from pygments.lexers import JavaLexer

from script_generator import VideoScript

logger = logging.getLogger(__name__)

WIDTH = 1080
HEIGHT = 1920


def _highlight_java(code: str) -> tuple[str, str]:
    formatter = HtmlFormatter(nowrap=False, noclasses=False, linenos=False, style="monokai")
    highlighted = highlight(code, JavaLexer(), formatter)
    css = formatter.get_style_defs(".code-bg .highlight")
    return highlighted, css


def _headline_font_size(headline: str) -> int:
    length = len(headline)
    if length <= 22:
        return 108
    if length <= 32:
        return 92
    if length <= 44:
        return 78
    return 66


def build_cover_html(script: VideoScript, channel_handle: str, badge_text: str | None = None) -> str:
    highlighted_code, pygments_css = _highlight_java(script.code_snippet)
    headline = html.escape(script.cover_headline.strip())
    subtext = html.escape(script.cover_subtext.strip())
    topic_badge = html.escape(script.topic_badge.strip())
    filename = html.escape(script.code_filename.strip())
    handle = html.escape(channel_handle.strip())
    pill_text = html.escape((badge_text or "JAVA INTERVIEW • 1 MIN").strip())
    title_px = _headline_font_size(script.cover_headline.strip())

    return f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8" />
<style>
  * {{
    box-sizing: border-box;
    margin: 0;
    padding: 0;
  }}
  html, body {{
    width: {WIDTH}px;
    height: {HEIGHT}px;
    overflow: hidden;
    background: #0D1117;
    color: #F0F6FC;
    font-family: "Inter", "Segoe UI", "Helvetica Neue", Arial, sans-serif;
  }}
  .canvas {{
    position: relative;
    width: {WIDTH}px;
    height: {HEIGHT}px;
    background:
      radial-gradient(circle at 18% 16%, rgba(245, 158, 11, 0.24), transparent 44%),
      radial-gradient(circle at 86% 78%, rgba(56, 189, 248, 0.22), transparent 46%),
      radial-gradient(circle at 50% 45%, rgba(99, 102, 241, 0.14), transparent 52%),
      #0D1117;
    display: flex;
    flex-direction: column;
    justify-content: space-between;
    padding: 88px 74px 92px 74px;
  }}
  .grid {{
    position: absolute;
    inset: 0;
    background-image:
      linear-gradient(rgba(255, 255, 255, 0.03) 1px, transparent 1px),
      linear-gradient(90deg, rgba(255, 255, 255, 0.03) 1px, transparent 1px);
    background-size: 64px 64px;
    pointer-events: none;
  }}
  .frame-border {{
    position: absolute;
    inset: 28px;
    border-radius: 36px;
    border: 2px solid rgba(245, 158, 11, 0.34);
    box-shadow:
      inset 0 0 80px rgba(56, 189, 248, 0.08),
      0 0 42px rgba(245, 158, 11, 0.14);
    pointer-events: none;
  }}
  .code-bg {{
    position: absolute;
    left: 52px;
    right: 52px;
    bottom: 200px;
    opacity: 0.30;
    transform: rotate(-3deg) scale(1.04);
    filter: blur(0.8px);
    pointer-events: none;
    overflow: hidden;
    border-radius: 26px;
    border: 1px solid rgba(148, 163, 184, 0.28);
    background: #161B22;
    padding: 36px 40px;
  }}
  .code-bg .highlight, .code-bg pre {{
    background: transparent !important;
    font-family: "JetBrains Mono", "Cascadia Code", "Consolas", "DejaVu Sans Mono", monospace;
    font-size: 27px;
    line-height: 1.55;
    white-space: pre;
  }}
  {pygments_css}
  .top-row {{
    position: relative;
    z-index: 2;
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: 20px;
  }}
  .pill-amber {{
    display: inline-flex;
    align-items: center;
    gap: 12px;
    padding: 16px 32px;
    border-radius: 999px;
    background: linear-gradient(135deg, #F59E0B, #FBBF24);
    color: #0D1117;
    font-size: 29px;
    font-weight: 900;
    letter-spacing: 2px;
    text-transform: uppercase;
    box-shadow: 0 12px 36px rgba(245, 158, 11, 0.42);
  }}
  .pill-topic {{
    padding: 14px 26px;
    border-radius: 999px;
    background: rgba(56, 189, 248, 0.14);
    border: 1.5px solid rgba(56, 189, 248, 0.5);
    color: #7DD3FC;
    font-size: 24px;
    font-weight: 700;
    letter-spacing: 1.5px;
    text-transform: uppercase;
  }}
  .hero {{
    position: relative;
    z-index: 2;
    margin-top: -190px;
    display: flex;
    flex-direction: column;
    gap: 34px;
  }}
  .accent-bar {{
    width: 140px;
    height: 10px;
    border-radius: 999px;
    background: linear-gradient(90deg, #F59E0B, #38BDF8);
    box-shadow: 0 0 24px rgba(245, 158, 11, 0.65);
  }}
  .headline {{
    font-size: {title_px}px;
    font-weight: 900;
    line-height: 1.07;
    letter-spacing: -2px;
    color: #FFFFFF;
    text-shadow: 0 14px 48px rgba(0, 0, 0, 0.65);
    max-width: 920px;
  }}
  .subtext {{
    font-size: 38px;
    font-weight: 500;
    line-height: 1.38;
    color: #CBD5E1;
    max-width: 880px;
  }}
  .chip-row {{
    display: flex;
    align-items: center;
    gap: 18px;
    margin-top: 8px;
  }}
  .file-chip {{
    display: inline-flex;
    align-items: center;
    gap: 12px;
    padding: 14px 26px;
    border-radius: 16px;
    background: rgba(22, 27, 34, 0.92);
    border: 1.5px solid rgba(148, 163, 184, 0.32);
    color: #E2E8F0;
    font-family: "JetBrains Mono", "Consolas", "DejaVu Sans Mono", monospace;
    font-size: 26px;
    font-weight: 600;
  }}
  .dot {{
    width: 14px;
    height: 14px;
    border-radius: 50%;
    background: #F59E0B;
    box-shadow: 0 0 14px rgba(245, 158, 11, 0.9);
  }}
  .footer {{
    position: relative;
    z-index: 2;
    display: flex;
    align-items: center;
    justify-content: space-between;
    padding-top: 28px;
    border-top: 1px solid rgba(148, 163, 184, 0.2);
  }}
  .brand {{
    font-size: 26px;
    font-weight: 800;
    letter-spacing: 2.5px;
    color: #94A3B8;
    text-transform: uppercase;
  }}
  .swipe {{
    font-size: 25px;
    font-weight: 700;
    color: #FBBF24;
    letter-spacing: 1px;
  }}
</style>
</head>
<body>
  <div class="canvas">
    <div class="grid"></div>
    <div class="frame-border"></div>
    <div class="code-bg">{highlighted_code}</div>

    <div class="top-row">
      <div class="pill-amber">{pill_text}</div>
      <div class="pill-topic">{topic_badge}</div>
    </div>

    <div class="hero">
      <div class="accent-bar"></div>
      <h1 class="headline">{headline}</h1>
      <p class="subtext">{subtext}</p>
      <div class="chip-row">
        <div class="file-chip"><span class="dot"></span>{filename}</div>
      </div>
    </div>

    <div class="footer">
      <div class="brand">{handle}</div>
      <div class="swipe">SHORTS &bull; REELS &bull; CODE</div>
    </div>
  </div>
</body>
</html>
"""


def generate_cover(
    script: VideoScript,
    output_path: Path,
    channel_handle: str | None = None,
    badge_text: str | None = None,
) -> Path:
    """Render cover thumbnail HTML with Playwright and save as 1080x1920 JPEG."""
    output_path.parent.mkdir(parents=True, exist_ok=True)
    handle = channel_handle or os.getenv("CHANNEL_HANDLE") or "JAVA INTERVIEW PREP"
    cover_html = build_cover_html(script, handle, badge_text=badge_text)

    logger.info("Rendering 1080x1920 cover image to %s", output_path)
    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        try:
            page = browser.new_page(viewport={"width": WIDTH, "height": HEIGHT}, device_scale_factor=1)
            page.set_content(cover_html, wait_until="load")
            page.screenshot(path=str(output_path), type="jpeg", quality=95)
        finally:
            browser.close()

    logger.info("Cover image saved (%d bytes)", output_path.stat().st_size)
    return output_path
