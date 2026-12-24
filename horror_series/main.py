"""Orchestrator for the 4-5 part Horror Cartoon Story Series pipeline."""

from __future__ import annotations

import argparse
import json
import logging
import os
import re
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

from dotenv import load_dotenv

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from horror_series.cover_generator import generate_horror_cover
from horror_series.scene_renderer import render_story_scenes
from horror_series.story_planner import DEFAULT_STATE_FILE, get_next_part, mark_part_published
from horror_series.video_renderer import render_horror_video
from horror_series.voice_mixer import generate_mixed_horror_voiceover
from script_generator import VideoScript, ComparisonCard, ConceptStep
from youtube_uploader import upload_short
from instagram_uploader import upload_reel

logger = logging.getLogger("horror_series")


def _safe_slug(text: str, max_len: int = 44) -> str:
    return re.sub(r"[^a-zA-Z0-9]+", "-", text).strip("-").lower()[:max_len].strip("-") or "story"


def run_pipeline(args: argparse.Namespace) -> int:
    start = time.monotonic()
    env_file = PROJECT_ROOT / ".env"
    if env_file.exists():
        load_dotenv(env_file, override=False)

    # 1. Get next part in active 4-5 part series (or generate a new series arc)
    lang = (args.lang or os.getenv("HORROR_LANGUAGE", "hi")).strip().lower()
    arc, part = get_next_part(
        state_file=DEFAULT_STATE_FILE,
        theme=args.theme,
        total_parts=args.parts,
        persist_new_arc=not args.dry_run,
        language=lang,
    )
    logger.info(
        "[1/5] Series='%s' | Part %d/%d: %s",
        arc.series_title,
        part.part_number,
        arc.total_parts,
        part.part_title,
    )

    ts = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S")
    run_dir = Path(args.output_dir) / f"{ts}_{_safe_slug(arc.series_id)}_part{part.part_number}"
    run_dir.mkdir(parents=True, exist_ok=True)

    narration = " ".join(
        [part.hook_line] + [sc.narration for sc in part.scenes] + [part.cliffhanger_cta]
    ).strip()

    # Save story & SEO text
    (run_dir / "story_part.json").write_text(part.model_dump_json(indent=2) + "\n", encoding="utf-8")
    (run_dir / "seo.txt").write_text(
        f"SERIES: {arc.series_title} (Part {part.part_number}/{arc.total_parts})\n"
        f"TITLE: {part.youtube_title}\n\n"
        f"DESCRIPTION:\n{part.youtube_description}\n\n"
        f"INSTAGRAM:\n{part.instagram_caption}\n\n"
        f"HASHTAGS: {' '.join(part.hashtags)}\n\n"
        f"NARRATION:\n{narration}\n",
        encoding="utf-8",
    )

    # 2. Mixed male + female horror-accent voiceover
    voice = generate_mixed_horror_voiceover(part, run_dir, language=lang)
    logger.info("[2/5] Voiceover ready: %.2fs", voice.duration_sec)

    # 3. Generate 9:16 spooky cartoon scene panels
    scene_paths = render_story_scenes(arc, part, run_dir / "scenes")
    logger.info("[3/5] Rendered %d scene images", len(scene_paths))

    # 4. Cover JPG
    cover_path = run_dir / "cover.jpg"
    handle = os.getenv("HORROR_CHANNEL_HANDLE") or os.getenv("CHANNEL_HANDLE") or "@dev.vibecoder-ai"
    generate_horror_cover(arc, part, scene_paths[0], cover_path, channel_handle=handle, language=lang)
    logger.info("[4/5] Cover image saved -> %s", cover_path.name)

    # 5. Animated MP4
    video_path = run_dir / "video.mp4"
    render_horror_video(arc, part, scene_paths, voice, video_path, fps=args.fps, channel_handle=handle)
    logger.info("[5/5] Video rendered -> %s", video_path.name)

    if args.dry_run:
        logger.info("Dry-run complete in %.2fs -> %s", time.monotonic() - start, run_dir)
        return 0

    # Allow optional dedicated HORROR_YOUTUBE_REFRESH_TOKEN if user uses a separate horror channel
    if os.getenv("HORROR_YOUTUBE_REFRESH_TOKEN"):
        os.environ["YOUTUBE_REFRESH_TOKEN"] = os.environ["HORROR_YOUTUBE_REFRESH_TOKEN"]

    pseudo_script = VideoScript(
        format_type="deep_dive", theme_id="security_rose", story_layout="concept_only",
        topic_badge="HORROR SERIES", hook=part.hook_line, hook_callout=part.part_title,
        core_concept=part.hook_line, flow_nodes=["Setup", "Twist", "Cliffhanger"],
        concept_steps=[ConceptStep(label=part.part_title, detail=part.hook_line[:45])],
        code_walkthrough="", pro_tip=part.cliffhanger_cta,
        comparison=ComparisonCard(bad_label="A", bad_text="A", good_label="B", good_text="B"),
        cta=part.cliffhanger_cta, full_script=narration, code_filename="Story.java",
        code_snippet="// Story", highlight_lines=[1], cover_headline=part.part_title,
        cover_subtext=arc.series_title, youtube_title=part.youtube_title,
        youtube_description=part.youtube_description, instagram_caption=part.instagram_caption,
        hashtags=part.hashtags, estimated_seconds=int(round(voice.duration_sec)),
    )

    yt_id = None
    ig_id = None
    if not args.skip_youtube and os.getenv("ENABLE_YOUTUBE", "true").lower() != "false":
        yt_id = upload_short(video_path, cover_path, pseudo_script)["video_id"]
    ig_uid = os.getenv("IG_USER_ID", "").strip()
    ig_tok = os.getenv("IG_ACCESS_TOKEN", "").strip()
    if not args.skip_instagram and ig_uid and ig_tok and not ig_uid.startswith("your_"):
        ig_id = upload_reel(video_path, cover_path, pseudo_script)["media_id"]

    if yt_id or ig_id:
        mark_part_published(arc, part, youtube_video_id=yt_id, instagram_media_id=ig_id)
    else:
        raise RuntimeError("No platforms uploaded successfully.")

    logger.info("Published Part %d/%d in %.2fs", part.part_number, arc.total_parts, time.monotonic() - start)
    return 0


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s | %(levelname)-7s | %(name)s | %(message)s", datefmt="%H:%M:%S")
    parser = argparse.ArgumentParser(description="4-5 Part Horror Cartoon Story Series pipeline.")
    parser.add_argument("--dry-run", action="store_true", help="Generate story, audio, scenes, cover & MP4 without uploading.")
    parser.add_argument("--theme", default=None, help="Custom horror series theme when starting a new arc.")
    parser.add_argument("--parts", type=int, default=4, help="Number of Shorts in a series arc (4 or 5).")
    parser.add_argument("--lang", default="hi", choices=["hi", "en"], help="Story & voice language (default: hi).")
    parser.add_argument("--fps", type=int, default=None)
    parser.add_argument("--output-dir", default=str(PROJECT_ROOT / "output" / "horror_series"))
    parser.add_argument("--skip-youtube", action="store_true")
    parser.add_argument("--skip-instagram", action="store_true")
    args = parser.parse_args()
    sys.exit(run_pipeline(args))


if __name__ == "__main__":
    main()
