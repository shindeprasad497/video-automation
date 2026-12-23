"""Render animated 1080x1920 vertical dark-IDE MP4 videos using Playwright + FFmpeg."""

from __future__ import annotations

import html
import json
import logging
import os
import shutil
import subprocess
from dataclasses import asdict
from pathlib import Path

from playwright.sync_api import sync_playwright
from pygments import highlight
from pygments.formatters import HtmlFormatter
from pygments.lexers import JavaLexer

from script_generator import VideoScript
from voice_generator import VoiceoverResult, WordTiming

logger = logging.getLogger(__name__)

WIDTH = 1080
HEIGHT = 1920
DEFAULT_FPS = 30


def _highlight_java_lines(code: str) -> tuple[list[str], str]:
    """Syntax-highlight Java code per line while keeping Pygments span colors."""
    formatter = HtmlFormatter(nowrap=True, noclasses=False, style="monokai")
    css = formatter.get_style_defs(".code-lines")
    lines = code.splitlines() or [""]
    html_lines: list[str] = []
    for line in lines:
        if not line.strip():
            html_lines.append("&nbsp;")
        else:
            # Highlight each line preserving leading indentation accurately
            leading = len(line) - len(line.lstrip(" "))
            indent_html = "&nbsp;" * leading
            rendered = highlight(line.lstrip(" "), JavaLexer(), formatter).rstrip("\n")
            html_lines.append(indent_html + rendered)
    return html_lines, css


def _compute_segment_windows(script: VideoScript, total_sec: float) -> list[dict]:
    """Proportionally map Hook/Core/Code/ProTip/CTA windows to real TTS duration."""
    segments = script.segment_list()
    weights = [max(1, len(text.split())) for _, text in segments]
    total_weight = sum(weights)
    windows: list[dict] = []
    cursor = 0.0
    for (label, text), weight in zip(segments, weights):
        dur = total_sec * (weight / total_weight)
        windows.append(
            {
                "label": label,
                "text": text,
                "start_ms": round(cursor * 1000.0, 2),
                "end_ms": round((cursor + dur) * 1000.0, 2),
            }
        )
        cursor += dur
    if windows:
        windows[-1]["end_ms"] = round(total_sec * 1000.0, 2)
    return windows


def _group_caption_phrases(words: list[WordTiming], max_words: int = 4, max_chars: int = 26) -> list[dict]:
    """Group word timings into bold short-form caption phrases preserving word-level highlights."""
    if not words:
        return []
    phrases: list[dict] = []
    bucket: list[dict] = []
    char_len = 0

    for w in words:
        token = w.text.strip()
        if not token:
            continue
        projected = char_len + len(token) + (1 if bucket else 0)
        if bucket and (len(bucket) >= max_words or projected > max_chars):
            phrases.append(
                {
                    "start_ms": bucket[0]["start_ms"],
                    "end_ms": bucket[-1]["end_ms"],
                    "words": bucket,
                }
            )
            bucket = []
            char_len = 0
        bucket.append({"text": token, "start_ms": w.start_ms, "end_ms": w.end_ms})
        char_len += len(token) + (1 if len(bucket) > 1 else 0)
        if token.endswith((".", "!", "?", ";")) and len(bucket) >= 2:
            phrases.append(
                {
                    "start_ms": bucket[0]["start_ms"],
                    "end_ms": bucket[-1]["end_ms"],
                    "words": bucket,
                }
            )
            bucket = []
            char_len = 0

    if bucket:
        phrases.append(
            {
                "start_ms": bucket[0]["start_ms"],
                "end_ms": bucket[-1]["end_ms"],
                "words": bucket,
            }
        )
    return phrases


def _code_font_size(code: str) -> int:
    lines = code.splitlines() or [""]
    max_len = max(len(line) for line in lines)
    num_lines = len(lines)
    if num_lines > 14 or max_len > 48:
        return 25
    if num_lines > 11 or max_len > 42:
        return 27
    if max_len > 36:
        return 29
    return 31


def build_video_html(
    script: VideoScript,
    voiceover: VoiceoverResult,
    channel_handle: str,
) -> str:
    html_lines, pygments_css = _highlight_java_lines(script.code_snippet)
    plain_lengths = [len(line) for line in (script.code_snippet.splitlines() or [""])]
    segments = _compute_segment_windows(script, voiceover.duration_sec)
    phrases = _group_caption_phrases(voiceover.word_timings)
    total_ms = round(voiceover.duration_sec * 1000.0, 2)
    font_px = _code_font_size(script.code_snippet)
    highlight_set = sorted(set(script.highlight_lines))

    # Locate the CODE EXAMPLE window for typing reveal sync
    code_seg = next((s for s in segments if s["label"] == "CODE EXAMPLE"), segments[0])
    code_reveal_start_ms = max(1200.0, code_seg["start_ms"] - 2800.0)
    code_reveal_end_ms = max(code_reveal_start_ms + 3000.0, code_seg["end_ms"] - 800.0)

    lines_markup = []
    for idx, line_html in enumerate(html_lines, start=1):
        hl_class = " is-key" if idx in highlight_set else ""
        lines_markup.append(
            f'<div class="code-line{hl_class}" data-line="{idx}" data-len="{plain_lengths[idx - 1]}">'
            f'<span class="ln">{idx:>2}</span>'
            f'<span class="lc">{line_html}</span>'
            f"</div>"
        )
    code_dom = "\n".join(lines_markup)

    payload_json = json.dumps(
        {
            "totalMs": total_ms,
            "segments": segments,
            "phrases": phrases,
            "codeRevealStartMs": code_reveal_start_ms,
            "codeRevealEndMs": code_reveal_end_ms,
            "highlightLines": highlight_set,
            "codeSegStartMs": code_seg["start_ms"],
            "codeSegEndMs": code_seg["end_ms"],
            "lineCount": len(html_lines),
        },
        ensure_ascii=False,
    )

    topic_badge = html.escape(script.topic_badge)
    headline = html.escape(script.cover_headline)
    filename = html.escape(script.code_filename)
    handle = html.escape(channel_handle)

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
  .stage {{
    position: relative;
    width: {WIDTH}px;
    height: {HEIGHT}px;
    padding: 66px 56px 76px 56px;
    display: flex;
    flex-direction: column;
    justify-content: space-between;
    background:
      radial-gradient(circle at 20% 12%, rgba(245, 158, 11, 0.16), transparent 42%),
      radial-gradient(circle at 82% 84%, rgba(56, 189, 248, 0.16), transparent 44%),
      #0D1117;
  }}
  .grid {{
    position: absolute;
    inset: 0;
    background-image:
      linear-gradient(rgba(255, 255, 255, 0.025) 1px, transparent 1px),
      linear-gradient(90deg, rgba(255, 255, 255, 0.025) 1px, transparent 1px);
    background-size: 64px 64px;
    pointer-events: none;
  }}
  .ambient-orb {{
    position: absolute;
    width: 520px;
    height: 520px;
    border-radius: 50%;
    background: radial-gradient(circle, rgba(99, 102, 241, 0.18), transparent 68%);
    pointer-events: none;
    top: 320px;
    left: 280px;
  }}
  .outer-glow {{
    position: absolute;
    inset: 22px;
    border-radius: 34px;
    border: 1.5px solid rgba(56, 189, 248, 0.24);
    box-shadow: inset 0 0 60px rgba(245, 158, 11, 0.05);
    pointer-events: none;
  }}
  .header {{
    position: relative;
    z-index: 3;
    display: flex;
    flex-direction: column;
    gap: 24px;
  }}
  .badges {{
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: 16px;
  }}
  .badge-brand {{
    display: inline-flex;
    align-items: center;
    gap: 10px;
    padding: 12px 24px;
    border-radius: 999px;
    background: linear-gradient(135deg, #F59E0B, #FBBF24);
    color: #0D1117;
    font-size: 22px;
    font-weight: 900;
    letter-spacing: 1.6px;
    text-transform: uppercase;
    box-shadow: 0 8px 26px rgba(245, 158, 11, 0.35);
  }}
  .badge-topic {{
    padding: 11px 22px;
    border-radius: 999px;
    background: rgba(56, 189, 248, 0.14);
    border: 1.5px solid rgba(56, 189, 248, 0.5);
    color: #7DD3FC;
    font-size: 20px;
    font-weight: 800;
    letter-spacing: 1.4px;
    text-transform: uppercase;
  }}
  .title-block {{
    display: flex;
    flex-direction: column;
    gap: 12px;
  }}
  .section-pill {{
    align-self: flex-start;
    padding: 8px 18px;
    border-radius: 10px;
    background: rgba(245, 158, 11, 0.14);
    border: 1px solid rgba(245, 158, 11, 0.48);
    color: #FCD34D;
    font-size: 20px;
    font-weight: 800;
    letter-spacing: 2px;
    text-transform: uppercase;
  }}
  .topic-title {{
    font-size: 52px;
    font-weight: 900;
    line-height: 1.1;
    letter-spacing: -1.2px;
    color: #FFFFFF;
  }}
  .ide-window {{
    position: relative;
    z-index: 3;
    border-radius: 26px;
    background: #161B22;
    border: 1.8px solid rgba(56, 189, 248, 0.35);
    box-shadow:
      0 26px 80px rgba(0, 0, 0, 0.62),
      0 0 36px rgba(56, 189, 248, 0.12);
    overflow: hidden;
    margin: 20px 0;
  }}
  .ide-window.is-focused {{
    border-color: rgba(245, 158, 11, 0.68);
    box-shadow:
      0 28px 90px rgba(0, 0, 0, 0.68),
      0 0 46px rgba(245, 158, 11, 0.22);
  }}
  .ide-chrome {{
    height: 62px;
    background: #0F141B;
    border-bottom: 1px solid rgba(148, 163, 184, 0.16);
    display: flex;
    align-items: center;
    justify-content: space-between;
    padding: 0 26px;
  }}
  .traffic {{
    display: flex;
    gap: 11px;
  }}
  .traffic span {{
    width: 16px;
    height: 16px;
    border-radius: 50%;
    display: inline-block;
  }}
  .traffic .r {{ background: #FF5F56; }}
  .traffic .y {{ background: #FFBD2E; }}
  .traffic .g {{ background: #27C93F; }}
  .ide-tab {{
    font-family: "JetBrains Mono", "Cascadia Code", "Consolas", "DejaVu Sans Mono", monospace;
    font-size: 22px;
    color: #E2E8F0;
    font-weight: 600;
    background: #161B22;
    padding: 8px 20px;
    border-radius: 10px 10px 0 0;
    border: 1px solid rgba(148, 163, 184, 0.18);
    border-bottom: none;
  }}
  .ide-lang {{
    font-size: 18px;
    font-weight: 700;
    color: #F59E0B;
    letter-spacing: 1.5px;
  }}
  .code-lines {{
    padding: 28px 24px 32px 24px;
    font-family: "JetBrains Mono", "Cascadia Code", "Consolas", "DejaVu Sans Mono", monospace;
    font-size: {font_px}px;
    line-height: 1.62;
    min-height: 540px;
    display: flex;
    flex-direction: column;
    justify-content: center;
    gap: 4px;
  }}
  .code-line {{
    display: flex;
    align-items: center;
    padding: 3px 14px 3px 8px;
    border-radius: 8px;
    border-left: 4px solid transparent;
    white-space: pre;
    overflow: hidden;
    clip-path: inset(0 100% 0 0);
    opacity: 0;
  }}
  .code-line.is-highlighted {{
    background: rgba(245, 158, 11, 0.14);
    border-left-color: #F59E0B;
    box-shadow: inset 0 0 24px rgba(245, 158, 11, 0.08);
  }}
  .ln {{
    width: 44px;
    flex-shrink: 0;
    color: #484F58;
    text-align: right;
    margin-right: 18px;
    font-size: {max(20, font_px - 4)}px;
    user-select: none;
  }}
  .lc {{
    color: #E6EDF3;
    flex: 1;
  }}
  {pygments_css}
  .caption-area {{
    position: relative;
    z-index: 4;
    min-height: 220px;
    display: flex;
    flex-direction: column;
    align-items: center;
    justify-content: center;
    gap: 24px;
  }}
  .caption-box {{
    max-width: 940px;
    padding: 24px 38px;
    border-radius: 22px;
    background: rgba(13, 17, 23, 0.88);
    border: 1.5px solid rgba(148, 163, 184, 0.25);
    box-shadow: 0 18px 48px rgba(0, 0, 0, 0.55);
    text-align: center;
    font-size: 50px;
    font-weight: 900;
    line-height: 1.24;
    letter-spacing: -0.5px;
    color: #F8FAFC;
    display: flex;
    flex-wrap: wrap;
    align-items: center;
    justify-content: center;
    column-gap: 18px;
    row-gap: 8px;
  }}
  .caption-word {{
    display: inline-block;
    color: #CBD5E1;
    transition: none;
  }}
  .caption-word.past {{
    color: #FFFFFF;
  }}
  .caption-word.active {{
    color: #FBBF24;
    text-shadow: 0 0 24px rgba(245, 158, 11, 0.55);
    transform: scale(1.06);
  }}
  .footer {{
    position: relative;
    z-index: 4;
    display: flex;
    flex-direction: column;
    gap: 16px;
  }}
  .footer-meta {{
    display: flex;
    align-items: center;
    justify-content: space-between;
    font-size: 21px;
    font-weight: 700;
    color: #94A3B8;
    letter-spacing: 1.6px;
  }}
  .progress-track {{
    width: 100%;
    height: 10px;
    border-radius: 999px;
    background: rgba(148, 163, 184, 0.2);
    overflow: hidden;
  }}
  .progress-fill {{
    height: 100%;
    width: 0%;
    border-radius: 999px;
    background: linear-gradient(90deg, #F59E0B, #38BDF8, #818CF8);
    box-shadow: 0 0 18px rgba(245, 158, 11, 0.65);
  }}
</style>
</head>
<body>
  <div class="stage">
    <div class="grid"></div>
    <div class="ambient-orb" id="orb"></div>
    <div class="outer-glow"></div>

    <div class="header" id="header">
      <div class="badges">
        <div class="badge-brand">JAVA INTERVIEW &bull; 1 MIN</div>
        <div class="badge-topic">{topic_badge}</div>
      </div>
      <div class="title-block">
        <div class="section-pill" id="sectionPill">HOOK</div>
        <h1 class="topic-title">{headline}</h1>
      </div>
    </div>

    <div class="ide-window" id="ideWindow">
      <div class="ide-chrome">
        <div class="traffic"><span class="r"></span><span class="y"></span><span class="g"></span></div>
        <div class="ide-tab">{filename}</div>
        <div class="ide-lang">JAVA 25</div>
      </div>
      <div class="code-lines" id="codeLines">
        {code_dom}
      </div>
    </div>

    <div class="caption-area">
      <div class="caption-box" id="captionBox"></div>
    </div>

    <div class="footer">
      <div class="footer-meta">
        <span>{handle}</span>
        <span id="timeLabel">0:00 / 1:00</span>
      </div>
      <div class="progress-track">
        <div class="progress-fill" id="progressFill"></div>
      </div>
    </div>
  </div>

<script>
const DATA = {payload_json};
const lines = Array.from(document.querySelectorAll('.code-line'));
const headerEl = document.getElementById('header');
const ideWindowEl = document.getElementById('ideWindow');
const sectionPillEl = document.getElementById('sectionPill');
const captionBoxEl = document.getElementById('captionBox');
const progressFillEl = document.getElementById('progressFill');
const timeLabelEl = document.getElementById('timeLabel');
const orbEl = document.getElementById('orb');

function easeOutCubic(x) {{
  const c = Math.max(0, Math.min(1, x));
  return 1 - Math.pow(1 - c, 3);
}}

function fmtSec(ms) {{
  const totalSec = Math.max(0, Math.floor(ms / 1000));
  const m = Math.floor(totalSec / 60);
  const s = totalSec % 60;
  return m + ':' + String(s).padStart(2, '0');
}}

function escapeHtml(str) {{
  return str.replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;');
}}

window.renderAtTime = function(tMs) {{
  const pct = Math.max(0, Math.min(100, (tMs / DATA.totalMs) * 100));
  progressFillEl.style.width = pct.toFixed(2) + '%';
  timeLabelEl.textContent = fmtSec(tMs) + ' / ' + fmtSec(DATA.totalMs);

  // Subtle breathing ambient orb drift
  const ox = 240 + Math.sin(tMs / 2400) * 120;
  const oy = 320 + Math.cos(tMs / 3100) * 90;
  orbEl.style.left = ox.toFixed(1) + 'px';
  orbEl.style.top = oy.toFixed(1) + 'px';

  // Smooth intro slide/fade
  const introP = easeOutCubic(tMs / 650);
  headerEl.style.opacity = introP.toFixed(3);
  headerEl.style.transform = 'translateY(' + ((1 - introP) * -28).toFixed(1) + 'px)';

  const ideP = easeOutCubic((tMs - 150) / 700);
  ideWindowEl.style.opacity = ideP.toFixed(3);
  ideWindowEl.style.transform = 'translateY(' + ((1 - ideP) * 34).toFixed(1) + 'px) scale(' + (0.97 + 0.03 * ideP).toFixed(4) + ')';

  // Active segment label & pill pop
  let activeSeg = DATA.segments[0];
  for (const seg of DATA.segments) {{
    if (tMs >= seg.start_ms && tMs <= seg.end_ms) {{
      activeSeg = seg;
      break;
    }}
  }}
  if (tMs > DATA.segments[DATA.segments.length - 1].end_ms) {{
    activeSeg = DATA.segments[DATA.segments.length - 1];
  }}
  sectionPillEl.textContent = activeSeg.label;
  const segAge = easeOutCubic((tMs - activeSeg.start_ms) / 300);
  sectionPillEl.style.transform = 'translateX(' + ((1 - segAge) * -14).toFixed(1) + 'px)';

  const inCodeFocus = tMs >= DATA.codeSegStartMs && tMs <= DATA.codeSegEndMs;
  if (inCodeFocus) {{
    ideWindowEl.classList.add('is-focused');
  }} else {{
    ideWindowEl.classList.remove('is-focused');
  }}

  // Typing-style line-by-line code reveal synced across the audio timeline
  const totalLines = lines.length;
  const revealSpan = Math.max(1000, DATA.codeRevealEndMs - DATA.codeRevealStartMs);
  const perLineMs = revealSpan / Math.max(1, totalLines);

  lines.forEach((lineEl, idx) => {{
    const lineStart = DATA.codeRevealStartMs + idx * perLineMs;
    const progress = (tMs - lineStart) / Math.max(220, perLineMs * 0.92);
    if (progress <= 0) {{
      lineEl.style.opacity = '0';
      lineEl.style.clipPath = 'inset(0 100% 0 0)';
    }} else if (progress >= 1) {{
      lineEl.style.opacity = '1';
      lineEl.style.clipPath = 'inset(0 0% 0 0)';
    }} else {{
      const eased = easeOutCubic(progress);
      const rightClip = (1 - eased) * 100;
      lineEl.style.opacity = Math.min(1, progress * 3).toFixed(3);
      lineEl.style.clipPath = 'inset(0 ' + rightClip.toFixed(1) + '% 0 0)';
    }}

    const lineNum = idx + 1;
    const isKey = DATA.highlightLines.includes(lineNum);
    if (isKey && (inCodeFocus || tMs >= DATA.codeSegStartMs)) {{
      lineEl.classList.add('is-highlighted');
    }} else {{
      lineEl.classList.remove('is-highlighted');
    }}
  }});

  // Word-synced bold captions with active-word amber highlight
  let activePhrase = null;
  for (const phrase of DATA.phrases) {{
    if (tMs >= phrase.start_ms - 80 && tMs <= phrase.end_ms + 220) {{
      activePhrase = phrase;
      break;
    }}
  }}
  if (!activePhrase && DATA.phrases.length > 0 && tMs > DATA.phrases[DATA.phrases.length - 1].end_ms) {{
    activePhrase = DATA.phrases[DATA.phrases.length - 1];
  }}

  if (activePhrase) {{
    const capAge = easeOutCubic((tMs - (activePhrase.start_ms - 80)) / 180);
    captionBoxEl.style.opacity = capAge.toFixed(3);
    captionBoxEl.style.transform = 'translateY(' + ((1 - capAge) * 14).toFixed(1) + 'px)';
    captionBoxEl.innerHTML = activePhrase.words.map((w) => {{
      let cls = 'caption-word';
      if (tMs >= w.start_ms && tMs <= w.end_ms + 70) {{
        cls += ' active';
      }} else if (tMs > w.end_ms + 70) {{
        cls += ' past';
      }}
      return '<span class="' + cls + '">' + escapeHtml(w.text) + '</span>';
    }}).join('');
  }} else {{
    captionBoxEl.style.opacity = '0';
  }}
}};

window.renderAtTime(0);
</script>
</body>
</html>
"""


def render_video(
    script: VideoScript,
    voiceover: VoiceoverResult,
    output_path: Path,
    fps: int | None = None,
    channel_handle: str | None = None,
) -> Path:
    """Render deterministic 1080x1920 H.264 MP4 synced to voiceover.mp3."""
    ffmpeg = shutil.which("ffmpeg")
    if not ffmpeg:
        raise RuntimeError(
            "FFmpeg was not found on PATH. Install FFmpeg (e.g., `winget install Gyan.FFmpeg` on Windows "
            "or `sudo apt-get install ffmpeg` on Linux) and re-run."
        )

    resolved_fps = fps or int(os.getenv("VIDEO_FPS", str(DEFAULT_FPS)))
    handle = channel_handle or os.getenv("CHANNEL_HANDLE") or "JAVA INTERVIEW PREP"
    output_path.parent.mkdir(parents=True, exist_ok=True)

    video_html = build_video_html(script, voiceover, handle)
    total_frames = max(1, int(round(voiceover.duration_sec * resolved_fps)))
    logger.info(
        "Rendering video: %dx%d @ %dfps, %.2fs (%d frames) -> %s",
        WIDTH,
        HEIGHT,
        resolved_fps,
        voiceover.duration_sec,
        total_frames,
        output_path,
    )

    ffmpeg_cmd = [
        ffmpeg,
        "-y",
        "-loglevel",
        "warning",
        "-f",
        "image2pipe",
        "-vcodec",
        "mjpeg",
        "-r",
        str(resolved_fps),
        "-i",
        "-",
        "-i",
        str(voiceover.audio_path),
        "-vf",
        "scale=in_range=full:out_range=tv,format=yuv420p",
        "-c:v",
        "libx264",
        "-preset",
        "medium",
        "-crf",
        "20",
        "-pix_fmt",
        "yuv420p",
        "-color_range",
        "tv",
        "-colorspace",
        "bt709",
        "-color_primaries",
        "bt709",
        "-color_trc",
        "bt709",
        "-c:a",
        "aac",
        "-ar",
        "44100",
        "-ac",
        "2",
        "-b:a",
        "192k",
        "-movflags",
        "+faststart",
        "-shortest",
        str(output_path),
    ]

    ffmpeg_proc = subprocess.Popen(
        ffmpeg_cmd,
        stdin=subprocess.PIPE,
        stderr=subprocess.PIPE,
    )

    try:
        assert ffmpeg_proc.stdin is not None
        with sync_playwright() as p:
            browser = p.chromium.launch(headless=True)
            try:
                page = browser.new_page(viewport={"width": WIDTH, "height": HEIGHT}, device_scale_factor=1)
                page.set_content(video_html, wait_until="load")

                for frame_idx in range(total_frames):
                    t_ms = (frame_idx / resolved_fps) * 1000.0
                    page.evaluate("t => window.renderAtTime(t)", t_ms)
                    frame_bytes = page.screenshot(type="jpeg", quality=92)
                    ffmpeg_proc.stdin.write(frame_bytes)
                    if frame_idx > 0 and frame_idx % (resolved_fps * 10) == 0:
                        logger.info("Render progress: %d / %d frames (%.0f%%)", frame_idx, total_frames, 100 * frame_idx / total_frames)
            finally:
                browser.close()
        ffmpeg_proc.stdin.close()
        stderr_out = ffmpeg_proc.stderr.read().decode("utf-8", errors="replace") if ffmpeg_proc.stderr else ""
        return_code = ffmpeg_proc.wait()
        if return_code != 0:
            raise RuntimeError(f"FFmpeg exited with code {return_code}: {stderr_out}")
    except Exception:
        if ffmpeg_proc.poll() is None:
            ffmpeg_proc.kill()
        raise

    logger.info("Video rendered successfully: %s (%.2f MB)", output_path, output_path.stat().st_size / (1024 * 1024))
    return output_path
