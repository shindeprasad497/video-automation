"""Render highly interactive, animated 1080x1920 vertical videos using Playwright + FFmpeg.

Every segment renders a distinct animated stage so there are zero static/empty seconds:
  - HOOK         : Instant animated question/callout card with pulsing ring (alive at 0:00!)
  - CORE CONCEPT : Animated flow diagram + sequential key takeaway cards
  - CODE EXAMPLE : Dark-IDE editor with live typing cursor & glowing active-line highlights
  - QUICK QUIZ   : Interactive A/B/C options + live countdown bar + answer reveal (quiz_qa mode)
  - PRO TIP      : Split animated Common Trap vs Senior Answer comparison card
  - FOLLOW (CTA) : Animated Save / Comment / Follow card
Plus continuous voice-reactive waveform bars, dynamic accent hue shifts, segmented progress bar,
and word-synced bold captions.
"""

from __future__ import annotations

import html
import json
import logging
import os
import shutil
import subprocess
from pathlib import Path

from playwright.sync_api import sync_playwright
from pygments import highlight
from pygments.formatters import HtmlFormatter
from pygments.lexers import JavaLexer

from script_generator import VideoScript, format_duration_badge
from voice_generator import VoiceoverResult, WordTiming

logger = logging.getLogger(__name__)

WIDTH = 1080
HEIGHT = 1920
DEFAULT_FPS = 30


def _highlight_java_lines(code: str) -> tuple[list[str], str]:
    formatter = HtmlFormatter(nowrap=True, noclasses=False, style="monokai")
    css = formatter.get_style_defs(".code-lines")
    lines = code.splitlines() or [""]
    html_lines: list[str] = []
    for line in lines:
        if not line.strip():
            html_lines.append("&nbsp;")
        else:
            leading = len(line) - len(line.lstrip(" "))
            indent_html = "&nbsp;" * leading
            rendered = highlight(line.lstrip(" "), JavaLexer(), formatter).rstrip("\n")
            html_lines.append(indent_html + rendered)
    return html_lines, css


def _compute_segment_windows(script: VideoScript, total_sec: float) -> list[dict]:
    segments = script.segment_list()
    weights = [max(4, len(text.split())) for _, text in segments]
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
        return 24
    if num_lines > 11 or max_len > 42:
        return 26
    if max_len > 36:
        return 28
    return 30


def build_video_html(
    script: VideoScript,
    voiceover: VoiceoverResult,
    channel_handle: str,
) -> str:
    html_lines, pygments_css = _highlight_java_lines(script.code_snippet)
    segments = _compute_segment_windows(script, voiceover.duration_sec)
    phrases = _group_caption_phrases(voiceover.word_timings)
    total_ms = round(voiceover.duration_sec * 1000.0, 2)
    font_px = _code_font_size(script.code_snippet)
    highlight_set = sorted(set(script.highlight_lines))

    badge_text = html.escape(format_duration_badge(voiceover.duration_sec, script.format_type))
    topic_badge = html.escape(script.topic_badge)
    headline = html.escape(script.cover_headline)
    hook_callout = html.escape(script.hook_callout)
    cover_subtext = html.escape(script.cover_subtext)
    filename = html.escape(script.code_filename)
    handle = html.escape(channel_handle)

    # Flow diagram markup
    flow_parts: list[str] = []
    for idx, node in enumerate(script.flow_nodes):
        flow_parts.append(f'<div class="flow-node" data-idx="{idx}">{html.escape(node)}</div>')
        if idx < len(script.flow_nodes) - 1:
            flow_parts.append(f'<div class="flow-arrow" data-idx="{idx}">&rarr;</div>')
    flow_dom = "\n".join(flow_parts)

    # Concept steps markup
    steps_dom = "\n".join(
        f'<div class="step-card" data-idx="{idx}">'
        f'<div class="step-num">0{idx + 1}</div>'
        f'<div class="step-body">'
        f'<div class="step-title">{html.escape(step.label)}</div>'
        f'<div class="step-detail">{html.escape(step.detail)}</div>'
        f'</div></div>'
        for idx, step in enumerate(script.concept_steps[:3])
    )

    # Code lines markup
    lines_dom = "\n".join(
        f'<div class="code-line" data-line="{idx}">'
        f'<span class="ln">{idx:>2}</span>'
        f'<span class="lc">{line_html}</span>'
        f'<span class="cursor">&#9612;</span>'
        f'</div>'
        for idx, line_html in enumerate(html_lines, start=1)
    )

    # Comparison card markup
    bad_label = html.escape(script.comparison.bad_label)
    bad_text = html.escape(script.comparison.bad_text)
    good_label = html.escape(script.comparison.good_label)
    good_text = html.escape(script.comparison.good_text)

    # Optional Quiz markup
    has_quiz = bool(script.quiz and script.format_type == "quiz_qa")
    quiz_dom = ""
    if has_quiz and script.quiz:
        opts_html = "\n".join(
            f'<div class="quiz-opt" data-idx="{idx}">{html.escape(opt)}</div>'
            for idx, opt in enumerate(script.quiz.options[:3])
        )
        quiz_dom = f"""
        <div class="stage-card stage-quiz" id="stageQuiz">
          <div class="quiz-eyebrow">PAUSE &amp; GUESS!</div>
          <div class="quiz-q">{html.escape(script.quiz.question)}</div>
          <div class="quiz-countdown"><div class="quiz-countdown-fill" id="quizTimerFill"></div></div>
          <div class="quiz-options">{opts_html}</div>
          <div class="quiz-explain" id="quizExplain">{html.escape(script.quiz.explanation)}</div>
        </div>
        """

    # Progress tick marks at segment boundaries
    ticks_dom = "\n".join(
        f'<div class="tick" style="left:{(seg["start_ms"] / total_ms) * 100:.2f}%"></div>'
        for seg in segments[1:]
    )

    payload_json = json.dumps(
        {
            "totalMs": total_ms,
            "segments": segments,
            "phrases": phrases,
            "highlightLines": highlight_set,
            "lineCount": len(html_lines),
            "flowCount": len(script.flow_nodes),
            "stepCount": len(script.concept_steps[:3]),
            "hasQuiz": has_quiz,
            "correctIndex": script.quiz.correct_index if (has_quiz and script.quiz) else -1,
            "allWords": [
                {"start_ms": w.start_ms, "end_ms": w.end_ms}
                for w in voiceover.word_timings
            ],
        },
        ensure_ascii=False,
    )

    wave_bars = "".join(f'<div class="wave-bar" data-bar="{i}"></div>' for i in range(18))

    return f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8" />
<style>
  * {{ box-sizing: border-box; margin: 0; padding: 0; }}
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
    padding: 62px 54px 68px 54px;
    display: flex;
    flex-direction: column;
    justify-content: space-between;
    background: #0D1117;
  }}
  .bg-grid {{
    position: absolute;
    inset: -64px;
    background-image:
      linear-gradient(rgba(255, 255, 255, 0.03) 1px, transparent 1px),
      linear-gradient(90deg, rgba(255, 255, 255, 0.03) 1px, transparent 1px);
    background-size: 64px 64px;
    pointer-events: none;
  }}
  .orb {{
    position: absolute;
    border-radius: 50%;
    filter: blur(18px);
    pointer-events: none;
  }}
  .orb-a {{
    width: 560px; height: 560px;
    background: radial-gradient(circle, rgba(245, 158, 11, 0.24), transparent 68%);
    top: -80px; left: -60px;
  }}
  .orb-b {{
    width: 600px; height: 600px;
    background: radial-gradient(circle, rgba(56, 189, 248, 0.22), transparent 68%);
    bottom: 80px; right: -100px;
  }}
  .outer-frame {{
    position: absolute;
    inset: 22px;
    border-radius: 34px;
    border: 1.8px solid rgba(245, 158, 11, 0.30);
    pointer-events: none;
  }}

  /* Header */
  .header {{
    position: relative;
    z-index: 5;
    display: flex;
    flex-direction: column;
    gap: 20px;
  }}
  .badges {{
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: 14px;
  }}
  .badge-brand {{
    padding: 12px 24px;
    border-radius: 999px;
    background: linear-gradient(135deg, #F59E0B, #FBBF24);
    color: #0D1117;
    font-size: 21px;
    font-weight: 900;
    letter-spacing: 1.6px;
    text-transform: uppercase;
    box-shadow: 0 8px 28px rgba(245, 158, 11, 0.42);
  }}
  .badge-topic {{
    padding: 11px 22px;
    border-radius: 999px;
    background: rgba(56, 189, 248, 0.14);
    border: 1.5px solid rgba(56, 189, 248, 0.55);
    color: #7DD3FC;
    font-size: 19px;
    font-weight: 800;
    letter-spacing: 1.4px;
    text-transform: uppercase;
  }}
  .section-row {{
    display: flex;
    align-items: center;
    gap: 14px;
  }}
  .live-dot {{
    width: 14px; height: 14px; border-radius: 50%;
    background: #F59E0B;
    box-shadow: 0 0 18px #F59E0B;
  }}
  .section-pill {{
    padding: 8px 18px;
    border-radius: 10px;
    background: rgba(245, 158, 11, 0.16);
    border: 1.2px solid rgba(245, 158, 11, 0.55);
    color: #FCD34D;
    font-size: 20px;
    font-weight: 800;
    letter-spacing: 2px;
    text-transform: uppercase;
  }}
  .topic-title {{
    font-size: 50px;
    font-weight: 900;
    line-height: 1.09;
    letter-spacing: -1.2px;
    color: #FFFFFF;
  }}

  /* Center interactive deck */
  .deck {{
    position: relative;
    z-index: 4;
    flex: 1;
    margin: 26px 0 18px 0;
    display: flex;
    align-items: center;
    justify-content: center;
  }}
  .stage-card {{
    position: absolute;
    left: 0; right: 0;
    opacity: 0;
    pointer-events: none;
    transform: translateY(40px) scale(0.96);
  }}

  /* Stage 1: HOOK (alive immediately at 0:00!) */
  .stage-hook {{
    border-radius: 32px;
    padding: 58px 46px;
    background: linear-gradient(155deg, rgba(30, 41, 59, 0.96), rgba(15, 23, 42, 0.96));
    border: 2px solid rgba(245, 158, 11, 0.65);
    box-shadow: 0 30px 90px rgba(0, 0, 0, 0.65), 0 0 60px rgba(245, 158, 11, 0.20);
    display: flex;
    flex-direction: column;
    align-items: center;
    text-align: center;
    gap: 32px;
    overflow: hidden;
  }}
  .hook-ring {{
    width: 118px; height: 118px;
    border-radius: 50%;
    border: 4px solid rgba(245, 158, 11, 0.85);
    background: rgba(245, 158, 11, 0.14);
    display: flex; align-items: center; justify-content: center;
    font-size: 60px; font-weight: 900; color: #FBBF24;
    box-shadow: 0 0 42px rgba(245, 158, 11, 0.55);
  }}
  .hook-eyebrow {{
    font-size: 22px; font-weight: 800; letter-spacing: 3px; color: #FBBF24;
    text-transform: uppercase;
  }}
  .hook-callout {{
    font-size: 56px; font-weight: 900; line-height: 1.14; color: #FFFFFF;
    letter-spacing: -1px;
  }}
  .hook-sub {{
    font-size: 30px; font-weight: 500; line-height: 1.38; color: #CBD5E1;
    max-width: 820px;
  }}
  .shimmer {{
    position: absolute; top: 0; bottom: 0; width: 220px;
    background: linear-gradient(90deg, transparent, rgba(255,255,255,0.08), transparent);
    transform: skewX(-20deg);
    left: -260px;
    pointer-events: none;
  }}

  /* Stage 2: CORE CONCEPT (Flow Diagram + 3 Animated Cards) */
  .stage-concept {{
    display: flex;
    flex-direction: column;
    gap: 30px;
  }}
  .flow-bar {{
    border-radius: 24px;
    padding: 24px 18px;
    background: rgba(22, 27, 34, 0.94);
    border: 1.6px solid rgba(56, 189, 248, 0.45);
    box-shadow: 0 20px 60px rgba(0,0,0,0.48);
    display: flex;
    align-items: center;
    justify-content: center;
    flex-wrap: wrap;
    gap: 9px;
  }}
  .flow-node {{
    padding: 13px 17px;
    border-radius: 14px;
    background: rgba(56, 189, 248, 0.14);
    border: 1.5px solid rgba(56, 189, 248, 0.45);
    color: #E0F2FE;
    font-size: 21px;
    font-weight: 800;
    opacity: 0.25;
    transform: scale(0.92);
  }}
  .flow-node.lit {{
    background: linear-gradient(135deg, #0284C7, #38BDF8);
    color: #0D1117;
    border-color: #7DD3FC;
    box-shadow: 0 0 28px rgba(56, 189, 248, 0.55);
    opacity: 1;
    transform: scale(1.04);
  }}
  .flow-arrow {{
    font-size: 32px; font-weight: 900; color: #38BDF8; opacity: 0.25;
  }}
  .flow-arrow.lit {{ opacity: 1; color: #FBBF24; }}
  .steps-list {{
    display: flex;
    flex-direction: column;
    gap: 20px;
  }}
  .step-card {{
    display: flex;
    align-items: center;
    gap: 24px;
    padding: 28px 32px;
    border-radius: 22px;
    background: rgba(22, 27, 34, 0.94);
    border: 1.5px solid rgba(148, 163, 184, 0.28);
    border-left: 6px solid #38BDF8;
    box-shadow: 0 18px 46px rgba(0, 0, 0, 0.45);
    opacity: 0;
    transform: translateX(-40px);
  }}
  .step-num {{
    font-family: "JetBrains Mono", "Consolas", monospace;
    font-size: 36px; font-weight: 900; color: #38BDF8;
    min-width: 58px;
  }}
  .step-title {{ font-size: 31px; font-weight: 800; color: #FFFFFF; margin-bottom: 6px; }}
  .step-detail {{ font-size: 25px; font-weight: 500; color: #CBD5E1; line-height: 1.32; }}

  /* Stage 3: CODE EXAMPLE (Dark IDE + Live Cursor) */
  .stage-code {{
    border-radius: 26px;
    background: #161B22;
    border: 2px solid rgba(245, 158, 11, 0.60);
    box-shadow: 0 30px 90px rgba(0, 0, 0, 0.68), 0 0 44px rgba(245, 158, 11, 0.18);
    overflow: hidden;
  }}
  .ide-chrome {{
    height: 62px;
    background: #0F141B;
    border-bottom: 1px solid rgba(148, 163, 184, 0.18);
    display: flex; align-items: center; justify-content: space-between;
    padding: 0 26px;
  }}
  .traffic {{ display: flex; gap: 11px; }}
  .traffic span {{ width: 15px; height: 15px; border-radius: 50%; }}
  .traffic .r {{ background: #FF5F56; }}
  .traffic .y {{ background: #FFBD2E; }}
  .traffic .g {{ background: #27C93F; }}
  .ide-tab {{
    font-family: "JetBrains Mono", "Consolas", monospace;
    font-size: 22px; color: #E2E8F0; font-weight: 700;
    background: #161B22; padding: 8px 20px; border-radius: 10px 10px 0 0;
  }}
  .ide-lang {{ font-size: 18px; font-weight: 800; color: #F59E0B; letter-spacing: 1.5px; }}
  .code-lines {{
    padding: 34px 22px 38px 22px;
    font-family: "JetBrains Mono", "Cascadia Code", "Consolas", "DejaVu Sans Mono", monospace;
    font-size: {font_px}px;
    line-height: 1.66;
    min-height: 540px;
    display: flex; flex-direction: column; justify-content: center; gap: 5px;
  }}
  .code-line {{
    display: flex; align-items: center;
    padding: 3px 12px 3px 8px;
    border-radius: 8px;
    border-left: 4px solid transparent;
    white-space: pre;
    overflow: hidden;
    opacity: 0;
  }}
  .code-line.is-highlighted {{
    background: rgba(245, 158, 11, 0.15);
    border-left-color: #F59E0B;
  }}
  .ln {{
    width: 44px; flex-shrink: 0; color: #484F58;
    text-align: right; margin-right: 16px; font-size: {max(19, font_px - 4)}px;
  }}
  .lc {{ color: #E6EDF3; }}
  .cursor {{ color: #FBBF24; opacity: 0; margin-left: 3px; font-size: {font_px}px; }}
  {pygments_css}

  /* Stage 4: Interactive QUIZ */
  .stage-quiz {{
    border-radius: 30px;
    padding: 44px 38px;
    background: linear-gradient(155deg, rgba(30, 27, 75, 0.96), rgba(15, 23, 42, 0.96));
    border: 2px solid rgba(167, 139, 250, 0.65);
    box-shadow: 0 30px 90px rgba(0, 0, 0, 0.66), 0 0 46px rgba(139, 92, 246, 0.25);
    display: flex; flex-direction: column; gap: 24px;
  }}
  .quiz-eyebrow {{
    align-self: flex-start;
    padding: 8px 20px; border-radius: 999px;
    background: rgba(244, 63, 94, 0.2); border: 1.5px solid #FB7185;
    color: #FDA4AF; font-size: 20px; font-weight: 900; letter-spacing: 2px;
  }}
  .quiz-q {{ font-size: 38px; font-weight: 900; line-height: 1.2; color: #FFFFFF; }}
  .quiz-countdown {{
    height: 10px; border-radius: 999px; background: rgba(255,255,255,0.14); overflow: hidden;
  }}
  .quiz-countdown-fill {{
    height: 100%; width: 100%;
    background: linear-gradient(90deg, #10B981, #F59E0B, #F43F5E);
  }}
  .quiz-options {{ display: flex; flex-direction: column; gap: 16px; }}
  .quiz-opt {{
    padding: 22px 26px; border-radius: 18px;
    background: rgba(15, 23, 42, 0.85);
    border: 1.8px solid rgba(148, 163, 184, 0.35);
    color: #E2E8F0; font-size: 29px; font-weight: 700;
  }}
  .quiz-opt.correct {{
    background: rgba(16, 185, 129, 0.24);
    border-color: #34D399;
    color: #A7F3D0;
    box-shadow: 0 0 28px rgba(16, 185, 129, 0.45);
  }}
  .quiz-opt.dimmed {{ opacity: 0.42; }}
  .quiz-explain {{
    padding: 18px 22px; border-radius: 16px;
    background: rgba(16, 185, 129, 0.14);
    border-left: 5px solid #34D399;
    color: #D1FAE5; font-size: 25px; font-weight: 600;
    opacity: 0;
  }}

  /* Stage 5: PRO TIP Comparison */
  .stage-tip {{
    display: flex; flex-direction: column; gap: 26px;
  }}
  .cmp-card {{
    padding: 36px 38px;
    border-radius: 26px;
    background: rgba(22, 27, 34, 0.96);
    box-shadow: 0 24px 66px rgba(0, 0, 0, 0.56);
    display: flex; flex-direction: column; gap: 14px;
  }}
  .cmp-bad {{
    border: 2px solid rgba(244, 63, 94, 0.55);
    border-left: 10px solid #F43F5E;
  }}
  .cmp-good {{
    border: 2px solid rgba(16, 185, 129, 0.65);
    border-left: 10px solid #10B981;
    box-shadow: 0 24px 66px rgba(0,0,0,0.56), 0 0 38px rgba(16, 185, 129, 0.18);
  }}
  .cmp-label {{
    font-size: 23px; font-weight: 900; letter-spacing: 2px; text-transform: uppercase;
  }}
  .cmp-bad .cmp-label {{ color: #FB7185; }}
  .cmp-good .cmp-label {{ color: #34D399; }}
  .cmp-text {{ font-size: 36px; font-weight: 800; line-height: 1.24; color: #FFFFFF; }}

  /* Stage 6: CTA */
  .stage-cta {{
    border-radius: 32px;
    padding: 58px 46px;
    background: linear-gradient(155deg, rgba(245, 158, 11, 0.18), rgba(15, 23, 42, 0.96));
    border: 2px solid rgba(245, 158, 11, 0.7);
    box-shadow: 0 28px 80px rgba(0,0,0,0.6), 0 0 48px rgba(245, 158, 11, 0.25);
    display: flex; flex-direction: column; align-items: center; text-align: center; gap: 28px;
  }}
  .cta-title {{ font-size: 56px; font-weight: 900; color: #FFFFFF; line-height: 1.1; }}
  .cta-actions {{
    display: flex; gap: 18px; flex-wrap: wrap; justify-content: center;
  }}
  .cta-pill {{
    padding: 18px 30px; border-radius: 999px;
    background: rgba(15, 23, 42, 0.9);
    border: 2px solid #FBBF24;
    color: #FDE68A; font-size: 26px; font-weight: 800; letter-spacing: 1px;
  }}
  .cta-handle {{
    font-family: "JetBrains Mono", "Consolas", monospace;
    font-size: 28px; font-weight: 800; color: #7DD3FC;
  }}

  /* Waveform + Captions */
  .caption-area {{
    position: relative;
    z-index: 6;
    display: flex;
    flex-direction: column;
    align-items: center;
    gap: 18px;
    min-height: 210px;
    justify-content: flex-end;
  }}
  .waveform {{
    display: flex;
    align-items: center;
    justify-content: center;
    gap: 7px;
    height: 44px;
  }}
  .wave-bar {{
    width: 7px;
    height: 10px;
    border-radius: 999px;
    background: linear-gradient(180deg, #FBBF24, #38BDF8);
    opacity: 0.75;
  }}
  .caption-box {{
    max-width: 960px;
    padding: 22px 38px;
    border-radius: 22px;
    background: rgba(13, 17, 23, 0.90);
    border: 1.6px solid rgba(148, 163, 184, 0.28);
    box-shadow: 0 18px 48px rgba(0, 0, 0, 0.6);
    text-align: center;
    font-size: 48px;
    font-weight: 900;
    line-height: 1.24;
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
  }}
  .caption-word.past {{ color: #FFFFFF; }}
  .caption-word.active {{
    color: #FBBF24;
    text-shadow: 0 0 24px rgba(245, 158, 11, 0.6);
    transform: scale(1.06);
  }}

  /* Footer progress */
  .footer {{
    position: relative;
    z-index: 6;
    display: flex;
    flex-direction: column;
    gap: 14px;
    margin-top: 22px;
  }}
  .footer-meta {{
    display: flex; align-items: center; justify-content: space-between;
    font-size: 21px; font-weight: 700; color: #94A3B8; letter-spacing: 1.5px;
  }}
  .progress-track {{
    position: relative;
    width: 100%; height: 12px; border-radius: 999px;
    background: rgba(148, 163, 184, 0.22);
    overflow: hidden;
  }}
  .progress-fill {{
    height: 100%; width: 0%; border-radius: 999px;
    background: linear-gradient(90deg, #F59E0B, #38BDF8, #A78BFA, #10B981);
    box-shadow: 0 0 18px rgba(245, 158, 11, 0.65);
  }}
  .tick {{
    position: absolute; top: 0; bottom: 0; width: 3px;
    background: rgba(13, 17, 23, 0.85);
  }}
</style>
</head>
<body>
  <div class="stage">
    <div class="bg-grid" id="bgGrid"></div>
    <div class="orb orb-a" id="orbA"></div>
    <div class="orb orb-b" id="orbB"></div>
    <div class="outer-frame" id="outerFrame"></div>

    <div class="header" id="header">
      <div class="badges">
        <div class="badge-brand">{badge_text}</div>
        <div class="badge-topic">{topic_badge}</div>
      </div>
      <div class="section-row">
        <div class="live-dot" id="liveDot"></div>
        <div class="section-pill" id="sectionPill">HOOK</div>
      </div>
      <h1 class="topic-title">{headline}</h1>
    </div>

    <div class="deck">
      <!-- HOOK -->
      <div class="stage-card stage-hook" id="stageHook">
        <div class="shimmer" id="hookShimmer"></div>
        <div class="hook-ring" id="hookRing">?</div>
        <div class="hook-eyebrow">INTERVIEW QUESTION</div>
        <div class="hook-callout">{hook_callout}</div>
        <div class="hook-sub">{cover_subtext}</div>
      </div>

      <!-- CORE CONCEPT -->
      <div class="stage-card stage-concept" id="stageConcept">
        <div class="flow-bar">{flow_dom}</div>
        <div class="steps-list">{steps_dom}</div>
      </div>

      <!-- CODE EXAMPLE -->
      <div class="stage-card stage-code" id="stageCode">
        <div class="ide-chrome">
          <div class="traffic"><span class="r"></span><span class="y"></span><span class="g"></span></div>
          <div class="ide-tab">{filename}</div>
          <div class="ide-lang">JAVA 25</div>
        </div>
        <div class="code-lines">{lines_dom}</div>
      </div>

      {quiz_dom}

      <!-- PRO TIP -->
      <div class="stage-card stage-tip" id="stageTip">
        <div class="cmp-card cmp-bad" id="cmpBad">
          <div class="cmp-label">&#10060; {bad_label}</div>
          <div class="cmp-text">{bad_text}</div>
        </div>
        <div class="cmp-card cmp-good" id="cmpGood">
          <div class="cmp-label">&#9989; {good_label}</div>
          <div class="cmp-text">{good_text}</div>
        </div>
      </div>

      <!-- CTA -->
      <div class="stage-card stage-cta" id="stageCta">
        <div class="cta-title">Save This &amp; Level Up!</div>
        <div class="cta-actions">
          <div class="cta-pill" id="ctaSave">&#128278; SAVE</div>
          <div class="cta-pill" id="ctaComment">&#128172; COMMENT</div>
          <div class="cta-pill" id="ctaFollow">&#10133; FOLLOW</div>
        </div>
        <div class="cta-handle">{handle}</div>
      </div>
    </div>

    <div class="caption-area">
      <div class="waveform" id="waveform">{wave_bars}</div>
      <div class="caption-box" id="captionBox"></div>
    </div>

    <div class="footer">
      <div class="footer-meta">
        <span>{handle}</span>
        <span id="timeLabel">0:00 / 1:00</span>
      </div>
      <div class="progress-track">
        <div class="progress-fill" id="progressFill"></div>
        {ticks_dom}
      </div>
    </div>
  </div>

<script>
const DATA = {payload_json};
const bgGrid = document.getElementById('bgGrid');
const orbA = document.getElementById('orbA');
const orbB = document.getElementById('orbB');
const outerFrame = document.getElementById('outerFrame');
const liveDot = document.getElementById('liveDot');
const sectionPill = document.getElementById('sectionPill');
const hookRing = document.getElementById('hookRing');
const hookShimmer = document.getElementById('hookShimmer');
const stageHook = document.getElementById('stageHook');
const stageConcept = document.getElementById('stageConcept');
const stageCode = document.getElementById('stageCode');
const stageQuiz = document.getElementById('stageQuiz');
const stageTip = document.getElementById('stageTip');
const stageCta = document.getElementById('stageCta');
const cmpBad = document.getElementById('cmpBad');
const cmpGood = document.getElementById('cmpGood');
const captionBox = document.getElementById('captionBox');
const progressFill = document.getElementById('progressFill');
const timeLabel = document.getElementById('timeLabel');
const flowNodes = Array.from(document.querySelectorAll('.flow-node'));
const flowArrows = Array.from(document.querySelectorAll('.flow-arrow'));
const stepCards = Array.from(document.querySelectorAll('.step-card'));
const codeLines = Array.from(document.querySelectorAll('.code-line'));
const waveBars = Array.from(document.querySelectorAll('.wave-bar'));
const quizOpts = Array.from(document.querySelectorAll('.quiz-opt'));
const quizTimerFill = document.getElementById('quizTimerFill');
const quizExplain = document.getElementById('quizExplain');
const ctaPills = [
  document.getElementById('ctaSave'),
  document.getElementById('ctaComment'),
  document.getElementById('ctaFollow'),
];

const ACCENTS = {{
  'HOOK': '#F59E0B',
  'CORE CONCEPT': '#38BDF8',
  'CODE EXAMPLE': '#F59E0B',
  'QUICK QUIZ': '#A78BFA',
  'PRO TIP': '#10B981',
  'FOLLOW': '#FBBF24',
}};

function clamp01(x) {{ return Math.max(0, Math.min(1, x)); }}
function easeOutCubic(x) {{ const c = clamp01(x); return 1 - Math.pow(1 - c, 3); }}
function fmtSec(ms) {{
  const totalSec = Math.max(0, Math.floor(ms / 1000));
  return Math.floor(totalSec / 60) + ':' + String(totalSec % 60).padStart(2, '0');
}}
function escapeHtml(s) {{
  return s.replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;');
}}

function setCardVisibility(el, active, progress) {{
  if (!el) return;
  if (!active) {{
    el.style.opacity = '0';
    el.style.transform = 'translateY(32px) scale(0.96)';
    return;
  }}
  const enter = easeOutCubic(progress / 0.14);
  el.style.opacity = enter.toFixed(3);
  el.style.transform = 'translateY(' + ((1 - enter) * 32).toFixed(1) + 'px) scale(' + (0.96 + 0.04 * enter).toFixed(4) + ')';
}}

window.renderAtTime = function(tMs) {{
  const pct = clamp01(tMs / DATA.totalMs) * 100;
  progressFill.style.width = pct.toFixed(2) + '%';
  timeLabel.textContent = fmtSec(tMs) + ' / ' + fmtSec(DATA.totalMs);

  // Continuous ambient motion (alive every single frame!)
  const drift = (tMs / 120) % 64;
  bgGrid.style.transform = 'translate(' + (-drift * 0.5).toFixed(1) + 'px, ' + (-drift * 0.5).toFixed(1) + 'px)';
  orbA.style.transform = 'translate(' + (Math.sin(tMs / 2100) * 90).toFixed(1) + 'px, ' + (Math.cos(tMs / 2600) * 70).toFixed(1) + 'px)';
  orbB.style.transform = 'translate(' + (Math.cos(tMs / 2400) * 90).toFixed(1) + 'px, ' + (Math.sin(tMs / 2900) * 70).toFixed(1) + 'px)';

  // Active segment
  let activeSeg = DATA.segments[0];
  for (const seg of DATA.segments) {{
    if (tMs >= seg.start_ms && tMs <= seg.end_ms) {{ activeSeg = seg; break; }}
  }}
  if (tMs > DATA.segments[DATA.segments.length - 1].end_ms) {{
    activeSeg = DATA.segments[DATA.segments.length - 1];
  }}
  const segDur = Math.max(1000, activeSeg.end_ms - activeSeg.start_ms);
  const segP = clamp01((tMs - activeSeg.start_ms) / segDur);
  const accent = ACCENTS[activeSeg.label] || '#F59E0B';

  sectionPill.textContent = activeSeg.label;
  sectionPill.style.borderColor = accent;
  sectionPill.style.color = accent;
  liveDot.style.background = accent;
  liveDot.style.boxShadow = '0 0 18px ' + accent;
  liveDot.style.transform = 'scale(' + (0.88 + 0.30 * Math.abs(Math.sin(tMs / 260))).toFixed(2) + ')';
  outerFrame.style.borderColor = accent + '55';

  // Toggle stage visibility
  const lbl = activeSeg.label;
  setCardVisibility(stageHook, lbl === 'HOOK', Math.max(0.14, segP)); // visible at frame 0!
  setCardVisibility(stageConcept, lbl === 'CORE CONCEPT', segP);
  setCardVisibility(stageCode, lbl === 'CODE EXAMPLE', segP);
  setCardVisibility(stageQuiz, lbl === 'QUICK QUIZ', segP);
  setCardVisibility(stageTip, lbl === 'PRO TIP', segP);
  setCardVisibility(stageCta, lbl === 'FOLLOW', segP);

  // HOOK animation (alive from t=0!)
  if (lbl === 'HOOK') {{
    const pulse = 1 + 0.08 * Math.sin(tMs / 240);
    hookRing.style.transform = 'scale(' + pulse.toFixed(3) + ') rotate(' + (Math.sin(tMs / 500) * 6).toFixed(1) + 'deg)';
    const shimmerX = -260 + ((tMs % 2400) / 2400) * 1450;
    hookShimmer.style.left = shimmerX.toFixed(1) + 'px';
  }}

  // CORE CONCEPT animation (sequential flow nodes + sliding step cards)
  if (lbl === 'CORE CONCEPT') {{
    flowNodes.forEach((node, i) => {{
      const lit = segP >= (i / Math.max(1, DATA.flowCount)) * 0.65;
      node.classList.toggle('lit', lit);
    }});
    flowArrows.forEach((arrow, i) => {{
      const lit = segP >= ((i + 0.5) / Math.max(1, DATA.flowCount)) * 0.65;
      arrow.classList.toggle('lit', lit);
    }});
    stepCards.forEach((card, i) => {{
      const start = 0.08 + i * 0.24;
      const p = easeOutCubic((segP - start) / 0.20);
      card.style.opacity = p.toFixed(3);
      card.style.transform = 'translateX(' + ((1 - p) * -44).toFixed(1) + 'px)';
    }});
  }}

  // CODE EXAMPLE animation (smooth typing reveal + live blinking cursor + key highlight)
  if (lbl === 'CODE EXAMPLE') {{
    const total = Math.max(1, codeLines.length);
    const typingEnd = 0.72;
    const perLine = typingEnd / total;
    const activeLineIdx = Math.min(total - 1, Math.floor(segP / perLine));
    const blinkOn = Math.floor(tMs / 320) % 2 === 0;

    codeLines.forEach((lineEl, i) => {{
      const start = i * perLine;
      const prog = clamp01((segP - start) / (perLine * 0.92));
      if (prog <= 0) {{
        lineEl.style.opacity = '0';
        lineEl.style.clipPath = 'inset(0 100% 0 0)';
      }} else {{
        const eased = easeOutCubic(prog);
        lineEl.style.opacity = Math.min(1, prog * 3).toFixed(3);
        lineEl.style.clipPath = 'inset(0 ' + ((1 - eased) * 100).toFixed(1) + '% 0 0)';
      }}
      const cursor = lineEl.querySelector('.cursor');
      if (cursor) {{
        cursor.style.opacity = (i === activeLineIdx && segP < 0.96 && blinkOn) ? '1' : '0';
      }}
      const isKey = DATA.highlightLines.includes(i + 1);
      lineEl.classList.toggle('is-highlighted', isKey && segP >= 0.38);
    }});
  }}

  // QUICK QUIZ animation (countdown bar -> answer reveal)
  if (lbl === 'QUICK QUIZ' && stageQuiz) {{
    const revealAt = 0.58;
    const timerP = clamp01(1 - segP / revealAt);
    quizTimerFill.style.width = (timerP * 100).toFixed(1) + '%';
    const revealed = segP >= revealAt;
    quizOpts.forEach((opt, i) => {{
      opt.classList.toggle('correct', revealed && i === DATA.correctIndex);
      opt.classList.toggle('dimmed', revealed && i !== DATA.correctIndex);
    }});
    quizExplain.style.opacity = revealed ? easeOutCubic((segP - revealAt) / 0.14).toFixed(3) : '0';
  }}

  // PRO TIP animation (Trap slides from left, Senior Answer from right)
  if (lbl === 'PRO TIP') {{
    const p1 = easeOutCubic(segP / 0.28);
    const p2 = easeOutCubic((segP - 0.24) / 0.28);
    cmpBad.style.opacity = p1.toFixed(3);
    cmpBad.style.transform = 'translateX(' + ((1 - p1) * -48).toFixed(1) + 'px)';
    cmpGood.style.opacity = p2.toFixed(3);
    cmpGood.style.transform = 'translateX(' + ((1 - p2) * 48).toFixed(1) + 'px)';
  }}

  // CTA animation (bouncing action pills)
  if (lbl === 'FOLLOW') {{
    ctaPills.forEach((pill, i) => {{
      if (!pill) return;
      const bounce = 1 + 0.07 * Math.max(0, Math.sin(tMs / 260 - i * 0.9));
      pill.style.transform = 'scale(' + bounce.toFixed(3) + ')';
    }});
  }}

  // Voice-reactive waveform bars
  let speaking = false;
  for (const w of DATA.allWords) {{
    if (tMs >= w.start_ms - 40 && tMs <= w.end_ms + 80) {{ speaking = true; break; }}
  }}
  waveBars.forEach((bar, i) => {{
    const base = speaking ? 14 : 6;
    const amp = speaking ? 26 : 5;
    const h = base + amp * Math.abs(Math.sin(tMs / (95 + i * 7) + i * 0.8));
    bar.style.height = h.toFixed(1) + 'px';
  }});

  // Word-synced bold captions with active-word amber highlight
  let activePhrase = null;
  for (const phrase of DATA.phrases) {{
    if (tMs >= phrase.start_ms - 80 && tMs <= phrase.end_ms + 240) {{
      activePhrase = phrase; break;
    }}
  }}
  if (!activePhrase && DATA.phrases.length > 0 && tMs > DATA.phrases[DATA.phrases.length - 1].end_ms) {{
    activePhrase = DATA.phrases[DATA.phrases.length - 1];
  }}
  if (activePhrase) {{
    const capAge = easeOutCubic((tMs - (activePhrase.start_ms - 80)) / 180);
    captionBox.style.opacity = capAge.toFixed(3);
    captionBox.style.transform = 'translateY(' + ((1 - capAge) * 12).toFixed(1) + 'px)';
    captionBox.innerHTML = activePhrase.words.map((w) => {{
      let cls = 'caption-word';
      if (tMs >= w.start_ms && tMs <= w.end_ms + 70) cls += ' active';
      else if (tMs > w.end_ms + 70) cls += ' past';
      return '<span class="' + cls + '">' + escapeHtml(w.text) + '</span>';
    }}).join('');
  }} else {{
    captionBox.style.opacity = '0';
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
    """Render deterministic 1080x1920 H.264/AAC MP4 synced to voiceover.mp3."""
    ffmpeg = shutil.which("ffmpeg")
    if not ffmpeg:
        raise RuntimeError(
            "FFmpeg was not found on PATH. Install FFmpeg and re-run."
        )

    resolved_fps = fps or int(os.getenv("VIDEO_FPS", str(DEFAULT_FPS)))
    handle = channel_handle or os.getenv("CHANNEL_HANDLE") or "JAVA INTERVIEW PREP"
    output_path.parent.mkdir(parents=True, exist_ok=True)

    # Hard cap guard: never exceed 120s output
    effective_duration = min(120.0, voiceover.duration_sec)
    if voiceover.duration_sec > 120.0:
        logger.warning(
            "Audio duration %.2fs exceeds 120s cap; video will be trimmed cleanly to 120s.",
            voiceover.duration_sec,
        )

    video_html = build_video_html(script, voiceover, handle)
    total_frames = max(1, int(round(effective_duration * resolved_fps)))
    logger.info(
        "Rendering interactive video (%s): %dx%d @ %dfps, %.2fs (%d frames) -> %s",
        script.format_type,
        WIDTH,
        HEIGHT,
        resolved_fps,
        effective_duration,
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
        "-t",
        f"{effective_duration:.2f}",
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
                    if frame_idx > 0 and frame_idx % (resolved_fps * 15) == 0:
                        logger.info(
                            "Render progress: %d / %d frames (%.0f%%)",
                            frame_idx,
                            total_frames,
                            100 * frame_idx / total_frames,
                        )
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
