"""Render animated 1080x1920 Horror Cartoon Series MP4 with Ken Burns zoom, eerie drone audio & captions."""

from __future__ import annotations

import base64
import html
import json
import logging
import os
import shutil
import subprocess
from pathlib import Path

from playwright.sync_api import sync_playwright

from horror_series.story_planner import HorrorSeriesArc, StoryPart
from voice_generator import VoiceoverResult

logger = logging.getLogger(__name__)

WIDTH = 1080
HEIGHT = 1920
DEFAULT_FPS = 24


def _compute_scene_ranges(voiceover: VoiceoverResult, scene_count: int, total_ms: float) -> list[list[float]]:
    """Align each scene's start/end ms with its corresponding spoken voice beat."""
    try:
        meta = json.loads(voiceover.timings_path.read_text(encoding="utf-8"))
        segs = meta.get("segments") or []
        # Segments layout: [hook, scene_1..scene_N, cliffhanger]
        if len(segs) >= scene_count + 2:
            ranges: list[list[float]] = []
            for i in range(scene_count):
                seg = segs[i + 1]
                start = 0.0 if i == 0 else float(seg["start_ms"])
                end = total_ms if i == scene_count - 1 else float(segs[i + 2]["start_ms"])
                ranges.append([round(start, 1), round(max(start + 200.0, end), 1)])
            return ranges
    except Exception:
        pass
    step = total_ms / max(1, scene_count)
    return [[round(i * step, 1), round((i + 1) * step, 1)] for i in range(scene_count)]


def _build_horror_html(
    arc: HorrorSeriesArc,
    part: StoryPart,
    scene_paths: list[Path],
    voiceover: VoiceoverResult,
    channel_handle: str,
) -> str:
    total_ms = round(voiceover.duration_sec * 1000.0, 2)
    scene_count = max(1, len(scene_paths))
    scene_ranges = _compute_scene_ranges(voiceover, scene_count, total_ms)

    # Group words into punchy thriller caption phrases
    phrases: list[dict] = []
    bucket: list[dict] = []
    for w in voiceover.word_timings:
        tok = w.text.strip()
        if not tok:
            continue
        bucket.append({"text": tok, "start_ms": w.start_ms, "end_ms": w.end_ms})
        if len(bucket) >= 4 or tok.endswith((".", "!", "?", ";", "।")):
            phrases.append({"start_ms": bucket[0]["start_ms"], "end_ms": bucket[-1]["end_ms"], "words": bucket})
            bucket = []
    if bucket:
        phrases.append({"start_ms": bucket[0]["start_ms"], "end_ms": bucket[-1]["end_ms"], "words": bucket})

    layer_chunks: list[str] = []
    for i, p in enumerate(scene_paths):
        svg_path = p.with_suffix(".svg")
        if svg_path.exists():
            svg_raw = svg_path.read_text(encoding="utf-8")
            layer_chunks.append(f'<div class="scene-layer" data-idx="{i}">{svg_raw}</div>')
        else:
            b64 = base64.b64encode(p.read_bytes()).decode("ascii")
            layer_chunks.append(
                f'<div class="scene-layer" data-idx="{i}"><img class="scene-img" src="data:image/jpeg;base64,{b64}" /></div>'
            )
    imgs_dom = "\n".join(layer_chunks)

    payload = json.dumps({
        "totalMs": total_ms,
        "sceneCount": scene_count,
        "sceneRanges": scene_ranges,
        "phrases": phrases,
    })

    badge = html.escape(f"PART {part.part_number} / {arc.total_parts}")
    series_title = html.escape(arc.series_title)
    ep_title = html.escape(part.part_title)
    handle = html.escape(channel_handle)

    return f"""<!DOCTYPE html>
<html>
<head><meta charset="utf-8" />
<link rel="preconnect" href="https://fonts.googleapis.com" />
<link rel="preconnect" href="https://fonts.gstatic.com" crossorigin />
<link href="https://fonts.googleapis.com/css2?family=Noto+Sans+Devanagari:wght@600;800;900&display=swap" rel="stylesheet" />
<style>
  * {{ box-sizing: border-box; margin: 0; padding: 0; }}
  html, body {{ width: {WIDTH}px; height: {HEIGHT}px; overflow: hidden; background: #050408; color: #FFF; font-family: "Noto Sans Devanagari", "Nirmala UI", "Inter", "Segoe UI", sans-serif; }}
  .stage {{ position: relative; width: {WIDTH}px; height: {HEIGHT}px; overflow: hidden; }}
  .scene-layer {{
    position: absolute; inset: 0; width: 1080px; height: 1920px;
    opacity: 0; transform-origin: center center;
  }}
  .scene-layer svg, .scene-img {{
    width: 1080px; height: 1920px; display: block; object-fit: cover;
  }}
  .anim-approach, .anim-flicker, .anim-scroll-x, .anim-sway, .anim-blink, .anim-shake {{
    transform-box: fill-box; transform-origin: center center;
  }}
  .vignette {{
    position: absolute; inset: 0; pointer-events: none;
    background: radial-gradient(circle at 50% 45%, transparent 32%, rgba(4, 3, 8, 0.92) 92%);
  }}
  .flash {{ position: absolute; inset: 0; background: #FFF; opacity: 0; pointer-events: none; }}
  .hud-top {{
    position: absolute; top: 64px; left: 54px; right: 54px; z-index: 4;
    display: flex; flex-direction: column; gap: 14px;
  }}
  .top-row {{ display: flex; justify-content: space-between; align-items: center; }}
  .pill-part {{
    padding: 11px 24px; border-radius: 999px;
    background: linear-gradient(135deg, #DC2626, #F97316);
    font-size: 21px; font-weight: 900; letter-spacing: 2px;
    box-shadow: 0 8px 26px rgba(220, 38, 38, 0.5);
  }}
  .pill-series {{
    padding: 10px 20px; border-radius: 999px;
    background: rgba(15, 10, 22, 0.8); border: 1.5px solid rgba(248, 113, 113, 0.55);
    color: #FCA5A5; font-size: 18px; font-weight: 800; letter-spacing: 1.4px; text-transform: uppercase;
  }}
  .ep-title {{ font-size: 46px; font-weight: 900; text-shadow: 0 10px 30px rgba(0,0,0,0.9); }}
  .caption-wrap {{
    position: absolute; left: 54px; right: 54px; bottom: 160px; z-index: 5;
    display: flex; justify-content: center;
  }}
  .caption-box {{
    max-width: 940px; padding: 20px 34px; border-radius: 20px;
    background: rgba(6, 5, 10, 0.86); border: 1.5px solid rgba(248, 113, 113, 0.35);
    display: flex; flex-wrap: wrap; justify-content: center; column-gap: 16px; row-gap: 6px;
    font-size: 46px; font-weight: 900; line-height: 1.24; text-align: center;
  }}
  .w {{ color: #CBD5E1; }}
  .w.past {{ color: #FFFFFF; }}
  .w.active {{ color: #F87171; text-shadow: 0 0 22px rgba(248, 113, 113, 0.8); transform: scale(1.06); }}
  .footer {{
    position: absolute; left: 54px; right: 54px; bottom: 64px; z-index: 5;
    display: flex; flex-direction: column; gap: 12px;
  }}
  .meta {{ display: flex; justify-content: space-between; font-size: 20px; font-weight: 700; color: #94A3B8; letter-spacing: 1.4px; }}
  .track {{ height: 10px; border-radius: 999px; background: rgba(255,255,255,0.18); overflow: hidden; }}
  .fill {{ height: 100%; width: 0%; background: linear-gradient(90deg, #DC2626, #F97316); }}
</style>
</head>
<body>
  <div class="stage">
    {imgs_dom}
    <div class="vignette"></div>
    <div class="flash" id="flash"></div>
    <div class="hud-top">
      <div class="top-row">
        <div class="pill-part">{badge}</div>
        <div class="pill-series">{series_title}</div>
      </div>
      <h1 class="ep-title">{ep_title}</h1>
    </div>
    <div class="caption-wrap"><div class="caption-box" id="capBox"></div></div>
    <div class="footer">
      <div class="meta"><span>{handle}</span><span id="tLabel">0:00 / 0:50</span></div>
      <div class="track"><div class="fill" id="pFill"></div></div>
    </div>
  </div>
<script>
const DATA = {payload};
const imgs = Array.from(document.querySelectorAll('.scene-layer'));
const flashEl = document.getElementById('flash');
const capBox = document.getElementById('capBox');
const pFill = document.getElementById('pFill');
const tLabel = document.getElementById('tLabel');

function clamp01(x) {{ return Math.max(0, Math.min(1, x)); }}
function fmt(ms) {{ const s = Math.max(0, Math.floor(ms/1000)); return Math.floor(s/60)+':'+String(s%60).padStart(2,'0'); }}
function esc(s) {{ return s.replace(/&/g,'&amp;').replace(/</g,'&lt;').replace(/>/g,'&gt;'); }}

window.renderAtTime = function(tMs) {{
  const pct = clamp01(tMs / DATA.totalMs) * 100;
  pFill.style.width = pct.toFixed(2) + '%';
  tLabel.textContent = fmt(tMs) + ' / ' + fmt(DATA.totalMs);

  let activeIdx = DATA.sceneCount - 1;
  for (let i = 0; i < DATA.sceneRanges.length; i++) {{
    if (tMs < DATA.sceneRanges[i][1]) {{ activeIdx = i; break; }}
  }}
  const [sStart, sEnd] = DATA.sceneRanges[activeIdx] || [0, DATA.totalMs];
  const sceneDur = Math.max(1, sEnd - sStart);
  const localT = Math.max(0, tMs - sStart);
  const localP = clamp01(localT / sceneDur);
  const tSec = tMs / 1000.0;

  imgs.forEach((layer, i) => {{
    if (i === activeIdx) {{
      layer.style.opacity = '1';
      const zoom = 1.0 + 0.08 * localP;
      const panX = (i % 2 === 0 ? 1 : -1) * 14 * localP;
      layer.style.transform = 'scale(' + zoom.toFixed(4) + ') translateX(' + panX.toFixed(1) + 'px)';

      layer.querySelectorAll('.anim-approach').forEach(el => {{
        const sc = 0.96 + 0.16 * localP;
        el.style.transform = 'scale(' + sc.toFixed(4) + ') translateY(' + (-18 * localP).toFixed(1) + 'px)';
      }});
      layer.querySelectorAll('.anim-scroll-x').forEach(el => {{
        const dx = ((tSec * 90) % 240) - 120;
        el.style.transform = 'translateX(' + dx.toFixed(1) + 'px)';
      }});
      layer.querySelectorAll('.anim-sway').forEach(el => {{
        const deg = Math.sin(tSec * 2.4) * 3.5;
        el.style.transform = 'rotate(' + deg.toFixed(2) + 'deg)';
      }});
      layer.querySelectorAll('.anim-shake').forEach(el => {{
        const sx = Math.sin(tSec * 28.0) * 3.5;
        const sy = Math.cos(tSec * 23.0) * 2.5;
        el.style.transform = 'translate(' + sx.toFixed(1) + 'px, ' + sy.toFixed(1) + 'px)';
      }});
      layer.querySelectorAll('.anim-flicker').forEach(el => {{
        const f = Math.sin(tSec * 19.0) * Math.sin(tSec * 7.3);
        el.style.opacity = f > 0.55 ? '0.25' : '1';
      }});
      layer.querySelectorAll('.anim-blink').forEach(el => {{
        const cycle = tSec % 3.2;
        const sy = (cycle > 2.95 && cycle < 3.12) ? 0.1 : 1.0;
        el.style.transform = 'scaleY(' + sy.toFixed(2) + ')';
      }});
    }} else {{
      layer.style.opacity = '0';
    }}
  }});

  // Brief lightning flash on scene transitions
  flashEl.style.opacity = (activeIdx > 0 && localT < 180) ? (0.35 * (1 - localT / 180)).toFixed(3) : '0';

  let phrase = null;
  for (const ph of DATA.phrases) {{
    if (tMs >= ph.start_ms - 80 && tMs <= ph.end_ms + 240) {{ phrase = ph; break; }}
  }}
  if (!phrase && DATA.phrases.length) phrase = DATA.phrases[DATA.phrases.length - 1];
  if (phrase) {{
    capBox.innerHTML = phrase.words.map(w => {{
      let c = 'w';
      if (tMs >= w.start_ms && tMs <= w.end_ms + 70) c += ' active';
      else if (tMs > w.end_ms + 70) c += ' past';
      return '<span class="' + c + '">' + esc(w.text) + '</span>';
    }}).join('');
  }}
}};
window.renderAtTime(0);
</script>
</body>
</html>"""


def render_horror_video(
    arc: HorrorSeriesArc,
    part: StoryPart,
    scene_paths: list[Path],
    voiceover: VoiceoverResult,
    output_path: Path,
    fps: int | None = None,
    channel_handle: str | None = None,
) -> Path:
    ffmpeg = shutil.which("ffmpeg")
    if not ffmpeg:
        raise RuntimeError("FFmpeg not found on PATH.")

    resolved_fps = fps or int(os.getenv("HORROR_VIDEO_FPS", str(DEFAULT_FPS)))
    handle = channel_handle or os.getenv("HORROR_CHANNEL_HANDLE") or os.getenv("CHANNEL_HANDLE") or "@dev.vibecoder-ai"
    output_path.parent.mkdir(parents=True, exist_ok=True)

    duration = min(120.0, voiceover.duration_sec)
    total_frames = max(1, int(round(duration * resolved_fps)))
    video_html = _build_horror_html(arc, part, scene_paths, voiceover, handle)

    logger.info("Rendering horror story Part %d/%d (%dfps, %.2fs)", part.part_number, arc.total_parts, resolved_fps, duration)

    # Mix voiceover with a synthetic spooky low-pass ambient drone (-22 dB) generated inside FFmpeg
    ffmpeg_cmd = [
        ffmpeg, "-y", "-loglevel", "warning",
        "-f", "image2pipe", "-vcodec", "mjpeg", "-r", str(resolved_fps), "-i", "-",
        "-i", str(voiceover.audio_path),
        "-f", "lavfi", "-t", f"{duration:.2f}",
        "-i", "anoisesrc=color=brown:amplitude=0.05",
        "-filter_complex",
        "[2:a]lowpass=f=180,volume=0.18[drone];[1:a][drone]amix=inputs=2:duration=first:dropout_transition=2[aout]",
        "-map", "0:v", "-map", "[aout]",
        "-vf", "scale=in_range=full:out_range=tv,format=yuv420p",
        "-c:v", "libx264", "-preset", "medium", "-crf", "20",
        "-pix_fmt", "yuv420p", "-color_range", "tv", "-colorspace", "bt709",
        "-c:a", "aac", "-ar", "44100", "-ac", "2", "-b:a", "192k",
        "-movflags", "+faststart", "-shortest", str(output_path),
    ]

    proc = subprocess.Popen(ffmpeg_cmd, stdin=subprocess.PIPE, stderr=subprocess.PIPE)
    try:
        assert proc.stdin is not None
        with sync_playwright() as p:
            b = p.chromium.launch(headless=True)
            try:
                page = b.new_page(viewport={"width": WIDTH, "height": HEIGHT}, device_scale_factor=1)
                page.set_content(video_html, wait_until="load")
                for idx in range(total_frames):
                    page.evaluate("t => window.renderAtTime(t)", (idx / resolved_fps) * 1000.0)
                    proc.stdin.write(page.screenshot(type="jpeg", quality=91))
            finally:
                b.close()
        proc.stdin.close()
        err = proc.stderr.read().decode("utf-8", errors="replace") if proc.stderr else ""
        if proc.wait() != 0:
            raise RuntimeError(f"FFmpeg failed: {err}")
    except Exception:
        if proc.poll() is None:
            proc.kill()
        raise

    return output_path
