"""Mixed male + female horror-accent voiceover synthesizer with eerie atmospheric FX."""

from __future__ import annotations

import asyncio
import json
import logging
import os
import shutil
import subprocess
from dataclasses import asdict
from pathlib import Path

from horror_series.story_planner import StoryPart
from voice_generator import (
    VoiceoverResult,
    WordTiming,
    _group_words_into_cues,
    _probe_audio_duration,
    _split_sentence_to_words,
    _synthesize_async,
    _write_srt,
    _write_vtt,
)

logger = logging.getLogger(__name__)

# British & Irish English neural voices with lowered pitch & slower pacing
# give a natural gothic/horror storytelling accent.
DEFAULT_MALE_VOICE = "en-GB-OliverNeural"
MALE_FALLBACK_VOICES = ("en-GB-OliverNeural", "en-US-AndrewMultilingualNeural", "en-US-GuyNeural")
DEFAULT_MALE_RATE = "-10%"
DEFAULT_MALE_PITCH = "-6Hz"

DEFAULT_FEMALE_VOICE = "en-GB-HollieNeural"
FEMALE_FALLBACK_VOICES = ("en-GB-HollieNeural", "en-US-AriaNeural", "en-IE-EmilyNeural", "en-IN-NeerjaNeural")
DEFAULT_FEMALE_RATE = "-8%"
DEFAULT_FEMALE_PITCH = "-5Hz"

INTER_BEAT_PAUSE_MS = 160


def _resolve_profile(gender: str) -> tuple[str, str, str]:
    if gender == "female":
        return (
            os.getenv("HORROR_FEMALE_VOICE", DEFAULT_FEMALE_VOICE),
            os.getenv("HORROR_FEMALE_RATE", DEFAULT_FEMALE_RATE),
            os.getenv("HORROR_FEMALE_PITCH", DEFAULT_FEMALE_PITCH),
        )
    return (
        os.getenv("HORROR_MALE_VOICE", DEFAULT_MALE_VOICE),
        os.getenv("HORROR_MALE_RATE", DEFAULT_MALE_RATE),
        os.getenv("HORROR_MALE_PITCH", DEFAULT_MALE_PITCH),
    )


def _build_segments(part: StoryPart) -> list[tuple[str, str]]:
    """Build ordered (gender, text) segments guaranteeing a male + female horror mix."""
    segments: list[tuple[str, str]] = []
    if part.hook_line.strip():
        segments.append(("male", part.hook_line.strip()))

    genders = [sc.voice_gender for sc in part.scenes]
    # Ensure scenes aren't 100% one gender if the LLM didn't vary them
    if len(set(genders)) <= 1 and len(part.scenes) >= 2:
        genders = ["female" if i % 2 == 0 else "male" for i in range(len(part.scenes))]

    for sc, g in zip(part.scenes, genders):
        text = sc.narration.strip()
        if text:
            segments.append((g, text))

    if part.cliffhanger_cta.strip():
        segments.append(("female", part.cliffhanger_cta.strip()))

    return segments


def _mix_segments_ffmpeg(
    segment_files: list[Path],
    output_mp3: Path,
    apply_horror_fx: bool = True,
) -> None:
    """Concatenate segment MP3s with short eerie pauses and subtle haunted room reverb."""
    ffmpeg = shutil.which("ffmpeg")
    if not ffmpeg:
        raise RuntimeError("ffmpeg is required for horror voice mixing.")

    inputs: list[str] = []
    filter_parts: list[str] = []
    concat_labels: list[str] = []
    pause_sec = INTER_BEAT_PAUSE_MS / 1000.0

    for idx, seg_path in enumerate(segment_files):
        inputs.extend(["-i", str(seg_path)])
        if idx < len(segment_files) - 1:
            filter_parts.append(f"[{idx}:a]apad=pad_dur={pause_sec:.3f}[a{idx}]")
            concat_labels.append(f"[a{idx}]")
        else:
            concat_labels.append(f"[{idx}:a]")

    n = len(segment_files)
    joined = "".join(concat_labels)
    if apply_horror_fx:
        # Subtle haunted-hall slapback + warm low-end presence while preserving speech clarity
        fx_chain = "aecho=0.8:0.72:42:0.16,equalizer=f=170:t=q:w=1.2:g=2.5,loudnorm=I=-16:TP=-1.5:LRA=9"
    else:
        fx_chain = "loudnorm=I=-16:TP=-1.5:LRA=9"

    filter_parts.append(f"{joined}concat=n={n}:v=0:a=1,{fx_chain}[outa]")
    filter_complex = ";".join(filter_parts)

    cmd = [
        ffmpeg,
        "-y",
        *inputs,
        "-filter_complex",
        filter_complex,
        "-map",
        "[outa]",
        "-c:a",
        "libmp3lame",
        "-b:a",
        "192k",
        str(output_mp3),
    ]
    proc = subprocess.run(cmd, capture_output=True, text=True, check=False)
    if proc.returncode != 0:
        raise RuntimeError(f"FFmpeg horror voice mixing failed:\n{proc.stderr[-1200:]}")


def _synthesize_with_fallback(
    text: str,
    seg_path: Path,
    gender: str,
    rate: str,
    pitch: str,
) -> tuple[str, list[WordTiming]]:
    """Try primary voice then fallbacks so transient Edge TTS voice drops never abort a run."""
    primary, _, _ = _resolve_profile(gender)
    pool = MALE_FALLBACK_VOICES if gender == "male" else FEMALE_FALLBACK_VOICES
    candidates: list[str] = []
    for v in (primary, *pool):
        if v not in candidates:
            candidates.append(v)

    last_exc: Exception | None = None
    for candidate in candidates:
        try:
            words = asyncio.run(_synthesize_async(text, seg_path, candidate, rate, pitch))
            return candidate, words
        except Exception as exc:
            last_exc = exc
            logger.warning("Voice %s failed (%s); trying fallback...", candidate, str(exc)[:110])
    raise RuntimeError(f"All {gender} horror voices failed: {last_exc}")


def generate_mixed_horror_voiceover(part: StoryPart, output_dir: Path) -> VoiceoverResult:
    """Synthesize a mixed male+female horror-accent voiceover with synced word timings."""
    output_dir.mkdir(parents=True, exist_ok=True)
    seg_dir = output_dir / "voice_segments"
    seg_dir.mkdir(parents=True, exist_ok=True)

    segments = _build_segments(part)
    if not segments:
        raise ValueError("StoryPart has no spoken text to synthesize.")

    apply_fx = os.getenv("HORROR_VOICE_FX", "true").lower() != "false"
    segment_files: list[Path] = []
    combined_words: list[WordTiming] = []
    segment_meta: list[dict] = []
    cursor_ms = 0.0

    for idx, (gender, text) in enumerate(segments, start=1):
        voice, rate, pitch = _resolve_profile(gender)
        seg_path = seg_dir / f"seg_{idx:02d}_{gender}.mp3"

        logger.info(
            "Synthesizing horror beat %d/%d [%s | %s rate=%s pitch=%s] (%d words)",
            idx,
            len(segments),
            gender,
            voice,
            rate,
            pitch,
            len(text.split()),
        )

        words_or_voice, words = _synthesize_with_fallback(text, seg_path, gender, rate, pitch)
        voice = words_or_voice
        last_end_ms = words[-1].end_ms if words else 0.0
        seg_dur_sec = _probe_audio_duration(seg_path, fallback_ms=last_end_ms)
        seg_dur_ms = seg_dur_sec * 1000.0

        if not words:
            words = _split_sentence_to_words(text, 0.0, seg_dur_ms)

        for w in words:
            combined_words.append(
                WordTiming(
                    text=w.text,
                    start_ms=cursor_ms + w.start_ms,
                    end_ms=cursor_ms + w.end_ms,
                )
            )

        segment_meta.append(
            {
                "index": idx,
                "gender": gender,
                "voice": voice,
                "rate": rate,
                "pitch": pitch,
                "start_ms": round(cursor_ms, 1),
                "duration_ms": round(seg_dur_ms, 1),
            }
        )
        segment_files.append(seg_path)
        cursor_ms += seg_dur_ms + (INTER_BEAT_PAUSE_MS if idx < len(segments) else 0)

    audio_path = output_dir / "voiceover.mp3"
    _mix_segments_ffmpeg(segment_files, audio_path, apply_horror_fx=apply_fx)

    duration_sec = _probe_audio_duration(audio_path, fallback_ms=cursor_ms)
    vtt_path = output_dir / "captions.vtt"
    srt_path = output_dir / "captions.srt"
    timings_path = output_dir / "word_timings.json"

    cues = _group_words_into_cues(combined_words, max_words=4, max_chars=28)
    _write_vtt(cues, vtt_path)
    _write_srt(cues, srt_path)
    timings_path.write_text(
        json.dumps(
            {
                "mode": "horror_mixed_male_female",
                "horror_fx": apply_fx,
                "duration_sec": round(duration_sec, 3),
                "segments": segment_meta,
                "words": [asdict(w) for w in combined_words],
            },
            indent=2,
            ensure_ascii=False,
        )
        + "\n",
        encoding="utf-8",
    )

    logger.info(
        "Mixed horror voiceover ready: %.2fs (%d segments, %d words, %d cues)",
        duration_sec,
        len(segments),
        len(combined_words),
        len(cues),
    )

    return VoiceoverResult(
        audio_path=audio_path,
        vtt_path=vtt_path,
        srt_path=srt_path,
        timings_path=timings_path,
        duration_sec=duration_sec,
        word_timings=combined_words,
    )
