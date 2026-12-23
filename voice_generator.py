"""Generate soft Indian-English MP3 voiceover + word-level timing & SRT/VTT captions via edge-tts."""

from __future__ import annotations

import asyncio
import json
import logging
import os
import shutil
import subprocess
from dataclasses import asdict, dataclass
from pathlib import Path

import edge_tts

logger = logging.getLogger(__name__)

DEFAULT_VOICE = "en-IN-NeerjaNeural"
DEFAULT_RATE = "-5%"
DEFAULT_PITCH = "+0Hz"


@dataclass
class WordTiming:
    text: str
    start_ms: float
    end_ms: float


@dataclass
class VoiceoverResult:
    audio_path: Path
    vtt_path: Path
    srt_path: Path
    timings_path: Path
    duration_sec: float
    word_timings: list[WordTiming]


def _format_timestamp(ms: float, vtt: bool = False) -> str:
    ms = max(0, int(round(ms)))
    hours, rem = divmod(ms, 3_600_000)
    minutes, rem = divmod(rem, 60_000)
    seconds, millis = divmod(rem, 1_000)
    sep = "." if vtt else ","
    return f"{hours:02d}:{minutes:02d}:{seconds:02d}{sep}{millis:03d}"


def _group_words_into_cues(words: list[WordTiming], max_words: int = 4, max_chars: int = 28) -> list[WordTiming]:
    """Group individual word timestamps into punchy short-form caption cues."""
    if not words:
        return []
    cues: list[WordTiming] = []
    bucket: list[WordTiming] = []
    char_len = 0

    for word in words:
        w_text = word.text.strip()
        if not w_text:
            continue
        projected = char_len + len(w_text) + (1 if bucket else 0)
        if bucket and (len(bucket) >= max_words or projected > max_chars):
            cues.append(
                WordTiming(
                    text=" ".join(w.text for w in bucket),
                    start_ms=bucket[0].start_ms,
                    end_ms=bucket[-1].end_ms,
                )
            )
            bucket = []
            char_len = 0
        bucket.append(word)
        char_len += len(w_text) + (1 if len(bucket) > 1 else 0)
        # Break early on sentence punctuation for natural phrasing
        if w_text.endswith((".", "!", "?", ";")) and len(bucket) >= 2:
            cues.append(
                WordTiming(
                    text=" ".join(w.text for w in bucket),
                    start_ms=bucket[0].start_ms,
                    end_ms=bucket[-1].end_ms,
                )
            )
            bucket = []
            char_len = 0

    if bucket:
        cues.append(
            WordTiming(
                text=" ".join(w.text for w in bucket),
                start_ms=bucket[0].start_ms,
                end_ms=bucket[-1].end_ms,
            )
        )
    return cues


def _write_vtt(cues: list[WordTiming], path: Path) -> None:
    lines = ["WEBVTT", ""]
    for cue in cues:
        start = _format_timestamp(cue.start_ms, vtt=True)
        end = _format_timestamp(max(cue.end_ms, cue.start_ms + 120), vtt=True)
        lines.append(f"{start} --> {end}")
        lines.append(cue.text)
        lines.append("")
    path.write_text("\n".join(lines), encoding="utf-8")


def _write_srt(cues: list[WordTiming], path: Path) -> None:
    lines: list[str] = []
    for idx, cue in enumerate(cues, start=1):
        start = _format_timestamp(cue.start_ms, vtt=False)
        end = _format_timestamp(max(cue.end_ms, cue.start_ms + 120), vtt=False)
        lines.append(str(idx))
        lines.append(f"{start} --> {end}")
        lines.append(cue.text)
        lines.append("")
    path.write_text("\n".join(lines), encoding="utf-8")


def _probe_audio_duration(audio_path: Path, fallback_ms: float) -> float:
    """Measure exact MP3 duration using ffprobe, falling back to mutagen or word timings."""
    ffprobe = shutil.which("ffprobe")
    if ffprobe:
        proc = subprocess.run(
            [
                ffprobe,
                "-v",
                "error",
                "-show_entries",
                "format=duration",
                "-of",
                "default=noprint_wrappers=1:nokey=1",
                str(audio_path),
            ],
            capture_output=True,
            text=True,
            check=False,
        )
        if proc.returncode == 0 and proc.stdout.strip():
            return float(proc.stdout.strip())

    try:
        from mutagen.mp3 import MP3

        return float(MP3(str(audio_path)).info.length)
    except Exception:
        pass

    return max(1.0, (fallback_ms + 350.0) / 1000.0)


def _split_sentence_to_words(sentence: str, start_ms: float, duration_ms: float) -> list[WordTiming]:
    """Fallback proportional timing split if only SentenceBoundary events arrive."""
    tokens = [t for t in sentence.split() if t.strip()]
    if not tokens:
        return []
    total_chars = sum(max(1, len(t)) for t in tokens)
    cursor = start_ms
    out: list[WordTiming] = []
    for token in tokens:
        share = duration_ms * (max(1, len(token)) / total_chars)
        out.append(WordTiming(text=token, start_ms=cursor, end_ms=cursor + share))
        cursor += share
    return out


async def _synthesize_async(
    text: str,
    audio_path: Path,
    voice: str,
    rate: str,
    pitch: str,
) -> list[WordTiming]:
    communicate = edge_tts.Communicate(
        text=text,
        voice=voice,
        rate=rate,
        pitch=pitch,
        boundary="WordBoundary",
    )
    word_timings: list[WordTiming] = []
    sentence_timings: list[WordTiming] = []

    with audio_path.open("wb") as audio_file:
        async for chunk in communicate.stream():
            ctype = chunk.get("type")
            if ctype == "audio":
                audio_file.write(chunk["data"])
            elif ctype == "WordBoundary":
                # edge-tts offsets and durations are in 100-nanosecond ticks (1 ms = 10,000 ticks)
                start_ms = chunk["offset"] / 10_000.0
                dur_ms = chunk["duration"] / 10_000.0
                word_timings.append(
                    WordTiming(
                        text=chunk["text"],
                        start_ms=start_ms,
                        end_ms=start_ms + dur_ms,
                    )
                )
            elif ctype == "SentenceBoundary":
                start_ms = chunk["offset"] / 10_000.0
                dur_ms = chunk["duration"] / 10_000.0
                sentence_timings.extend(_split_sentence_to_words(chunk["text"], start_ms, dur_ms))

    if word_timings:
        return word_timings
    if sentence_timings:
        logger.info("No WordBoundary events received; using SentenceBoundary proportional timings.")
        return sentence_timings

    # Last-resort even fallback (populated with real duration after probing)
    return []


def generate_voiceover(
    text: str,
    output_dir: Path,
    voice: str | None = None,
    rate: str | None = None,
    pitch: str | None = None,
) -> VoiceoverResult:
    """Generate MP3 audio, word-level JSON timings, and VTT/SRT captions."""
    output_dir.mkdir(parents=True, exist_ok=True)
    resolved_voice = voice or os.getenv("TTS_VOICE") or DEFAULT_VOICE
    resolved_rate = rate or os.getenv("TTS_RATE") or DEFAULT_RATE
    resolved_pitch = pitch or os.getenv("TTS_PITCH") or DEFAULT_PITCH

    audio_path = output_dir / "voiceover.mp3"
    vtt_path = output_dir / "captions.vtt"
    srt_path = output_dir / "captions.srt"
    timings_path = output_dir / "word_timings.json"

    logger.info(
        "Synthesizing voiceover voice=%s rate=%s pitch=%s (%d words)",
        resolved_voice,
        resolved_rate,
        resolved_pitch,
        len(text.split()),
    )

    word_timings = asyncio.run(
        _synthesize_async(text, audio_path, resolved_voice, resolved_rate, resolved_pitch)
    )

    last_end_ms = word_timings[-1].end_ms if word_timings else 0.0
    duration_sec = _probe_audio_duration(audio_path, fallback_ms=last_end_ms)

    if not word_timings:
        word_timings = _split_sentence_to_words(text, 0.0, duration_sec * 1000.0)

    cues = _group_words_into_cues(word_timings, max_words=4, max_chars=28)
    _write_vtt(cues, vtt_path)
    _write_srt(cues, srt_path)
    timings_path.write_text(
        json.dumps(
            {
                "voice": resolved_voice,
                "rate": resolved_rate,
                "pitch": resolved_pitch,
                "duration_sec": round(duration_sec, 3),
                "words": [asdict(w) for w in word_timings],
            },
            indent=2,
            ensure_ascii=False,
        )
        + "\n",
        encoding="utf-8",
    )

    logger.info(
        "Voiceover generated: %.2fs audio, %d word timings, %d caption cues",
        duration_sec,
        len(word_timings),
        len(cues),
    )

    return VoiceoverResult(
        audio_path=audio_path,
        vtt_path=vtt_path,
        srt_path=srt_path,
        timings_path=timings_path,
        duration_sec=duration_sec,
        word_timings=word_timings,
    )
