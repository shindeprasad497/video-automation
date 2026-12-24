"""Main orchestrator for the daily 60-second Java Interview vertical video pipeline."""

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

PROJECT_ROOT = Path(__file__).resolve().parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from cover_generator import generate_cover
from instagram_uploader import upload_reel
from script_generator import format_duration_badge, format_seo_text, generate_script
from topic_picker import DEFAULT_STATE_FILE, load_state, mark_published, pick_next_topic, resolve_notes_dir
from video_renderer import render_video
from voice_generator import generate_voiceover
from youtube_uploader import upload_short

TRENDING_KEYWORDS = (
    "virtual_threads",
    "spring_modulith",
    "kafka",
    "spring_ai",
    "agentic_ai",
    "java_22_to_27",
)


def _resolve_mode(requested_mode: str, source_file: str) -> str:
    if requested_mode != "auto":
        return requested_mode
    low = source_file.lower()
    if "spot_the_bug" in low:
        return "quiz_qa"
    published_count = len(load_state(DEFAULT_STATE_FILE).get("published", []))
    # Every 3rd video -> interactive quiz/Q&A challenge to boost comments & watch time
    if (published_count + 1) % 3 == 0:
        return "quiz_qa"
    if source_file.startswith(("ai-engineering/", "spring-boot-4/")) or any(k in low for k in TRENDING_KEYWORDS):
        return "trending"
    return "auto"

logger = logging.getLogger("video_automation")


def _configure_logging(verbose: bool = False) -> None:
    level = logging.DEBUG if verbose else logging.INFO
    logging.basicConfig(
        level=level,
        format="%(asctime)s | %(levelname)-7s | %(name)s | %(message)s",
        datefmt="%H:%M:%S",
    )


def _safe_slug(text: str, max_len: int = 48) -> str:
    slug = re.sub(r"[^a-zA-Z0-9]+", "-", text).strip("-").lower()
    return slug[:max_len].strip("-") or "video"


def run_pipeline(args: argparse.Namespace) -> int:
    start_total = time.monotonic()
    timestamp = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S")

    # Load local .env if present without overriding CI environment variables
    env_file = PROJECT_ROOT / ".env"
    if env_file.exists():
        load_dotenv(env_file, override=False)

    notes_dir = resolve_notes_dir(args.notes_dir)
    logger.info("Notes repository: %s", notes_dir)

    # 1. Pick next unpublished interview topic
    t0 = time.monotonic()
    topic = pick_next_topic(
        repo_root=notes_dir,
        state_file=DEFAULT_STATE_FILE,
        topic_id=args.topic_id,
    )
    logger.info(
        "[1/6] Topic selected in %.2fs: %s (%s)",
        time.monotonic() - t0,
        topic.question,
        topic.source_file,
    )

    run_dir = Path(args.output_dir) / f"{timestamp}_{_safe_slug(topic.question)}"
    run_dir.mkdir(parents=True, exist_ok=True)
    logger.info("Output directory: %s", run_dir)

    # 2. Generate dynamic-length (<=2 min) interactive script, visuals, code & SEO via Gemini API
    t0 = time.monotonic()
    effective_mode = _resolve_mode(args.mode, topic.source_file)
    logger.info("Video mode selected: %s (requested=%s)", effective_mode, args.mode)
    script = generate_script(topic, mode=effective_mode)
    script_json_path = run_dir / "script.json"
    script_json_path.write_text(script.model_dump_json(indent=2) + "\n", encoding="utf-8")

    seo_path = run_dir / "seo.txt"
    seo_path.write_text(format_seo_text(script, topic), encoding="utf-8")
    logger.info(
        "[2/6] Script & SEO generated in %.2fs (format=%s) -> %s, %s",
        time.monotonic() - t0,
        script.format_type,
        script_json_path.name,
        seo_path.name,
    )

    # 3. Synthesize soft Indian-English MP3 voiceover + word timings + VTT/SRT
    t0 = time.monotonic()
    voiceover = generate_voiceover(script.full_script, run_dir)
    logger.info(
        "[3/6] Voiceover generated in %.2fs (%.2fs audio)",
        time.monotonic() - t0,
        voiceover.duration_sec,
    )

    # 4. Render 1080x1920 high-contrast cover JPG with dynamic format/duration pill
    t0 = time.monotonic()
    cover_path = run_dir / "cover.jpg"
    badge_text = format_duration_badge(min(120.0, voiceover.duration_sec), script.format_type, script.story_layout)
    generate_cover(script, cover_path, badge_text=badge_text)
    logger.info("[4/6] Cover image generated in %.2fs (%s, theme=%s) -> %s", time.monotonic() - t0, badge_text, script.theme_id, cover_path.name)

    # 5. Render animated 1080x1920 dynamic-theme MP4 synced to voiceover
    t0 = time.monotonic()
    video_path = run_dir / "video.mp4"
    render_video(script, voiceover, video_path, fps=args.fps)
    logger.info("[5/6] Video rendered in %.2fs -> %s", time.monotonic() - t0, video_path.name)

    summary = {
        "topic_id": topic.topic_id,
        "source_file": topic.source_file,
        "question": topic.question,
        "format_type": script.format_type,
        "story_layout": script.story_layout,
        "theme_id": script.theme_id,
        "youtube_title": script.youtube_title,
        "duration_sec": round(voiceover.duration_sec, 2),
        "video_path": str(video_path),
        "cover_path": str(cover_path),
        "seo_path": str(seo_path),
        "dry_run": args.dry_run,
        "youtube": None,
        "instagram": None,
    }

    # 6. Publish (unless --dry-run)
    if args.dry_run:
        logger.info("[6/6] Dry-run enabled — skipping YouTube & Instagram uploads.")
        if args.mark_published:
            mark_published(topic, title=script.youtube_title)
            logger.info("Marked topic as published (--mark-published).")
    else:
        youtube_video_id: str | None = None
        instagram_media_id: str | None = None
        errors: list[str] = []

        skip_youtube = args.skip_youtube or os.getenv("ENABLE_YOUTUBE", "true").lower() == "false"
        ig_uid = os.getenv("IG_USER_ID", "").strip()
        ig_tok = os.getenv("IG_ACCESS_TOKEN", "").strip()
        ig_configured = bool(
            ig_uid and ig_tok and not ig_uid.startswith("your_") and not ig_tok.startswith("your_")
        )
        ig_enabled = os.getenv("ENABLE_INSTAGRAM", "auto").lower()
        skip_instagram = (
            args.skip_instagram
            or ig_enabled == "false"
            or (ig_enabled == "auto" and not ig_configured)
        )

        if not skip_youtube:
            try:
                yt_res = upload_short(video_path, cover_path, script)
                youtube_video_id = yt_res["video_id"]
                summary["youtube"] = yt_res
            except Exception as exc:
                logger.exception("YouTube Shorts upload failed: %s", exc)
                errors.append(f"YouTube: {exc}")
        else:
            logger.info("Skipping YouTube Shorts upload (disabled).")

        if not skip_instagram:
            try:
                ig_res = upload_reel(
                    video_path,
                    cover_path,
                    script,
                    keep_temp_release=args.keep_temp_release,
                )
                instagram_media_id = ig_res["media_id"]
                summary["instagram"] = ig_res
            except Exception as exc:
                logger.exception("Instagram Reels upload failed: %s", exc)
                errors.append(f"Instagram: {exc}")
        else:
            logger.info("Skipping Instagram Reels upload (disabled or IG credentials not configured).")

        if youtube_video_id or instagram_media_id:
            mark_published(
                topic,
                title=script.youtube_title,
                youtube_video_id=youtube_video_id,
                instagram_media_id=instagram_media_id,
            )
            logger.info(
                "Updated %s (youtube_id=%s, instagram_id=%s)",
                DEFAULT_STATE_FILE.name,
                youtube_video_id,
                instagram_media_id,
            )
        else:
            logger.error("No platforms succeeded! Topic NOT marked as published.")
            if errors:
                raise RuntimeError("Publishing failed on all platforms: " + " | ".join(errors))

        if errors:
            logger.warning("Partial publish completed with errors: %s", " | ".join(errors))

    summary_path = run_dir / "summary.json"
    summary_path.write_text(json.dumps(summary, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    logger.info("Pipeline finished in %.2fs. Summary: %s", time.monotonic() - start_total, summary_path)
    return 0


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Generate and publish a 60s vertical Java interview video (YouTube Shorts + Instagram Reels)."
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Run full generation (script, audio, cover, MP4, SEO) into output/ without uploading.",
    )
    parser.add_argument(
        "--notes-dir",
        default=None,
        help="Path to java-interview-preparation markdown notes repo (defaults to NOTES_REPO_PATH, ./notes, or ../java-interview-preparation).",
    )
    parser.add_argument(
        "--topic-id",
        default=None,
        help="Optional topic ID (or substring) from topic_picker.py --stats/--next.",
    )
    parser.add_argument(
        "--mode",
        choices=["auto", "standard", "quiz_qa", "trending"],
        default="auto",
        help="Video format mode: auto (rotates quiz_qa/trending/dynamic), standard, quiz_qa, or trending.",
    )
    parser.add_argument(
        "--output-dir",
        default=str(PROJECT_ROOT / "output"),
        help="Directory where generated run folders are saved (default: ./output).",
    )
    parser.add_argument(
        "--fps",
        type=int,
        default=None,
        help="Override video FPS (default from VIDEO_FPS env var or 30).",
    )
    parser.add_argument("--skip-youtube", action="store_true", help="Skip YouTube Shorts upload.")
    parser.add_argument("--skip-instagram", action="store_true", help="Skip Instagram Reels upload.")
    parser.add_argument(
        "--keep-temp-release",
        action="store_true",
        help="Keep the temporary GitHub Release created for Instagram hosting (for debugging).",
    )
    parser.add_argument(
        "--mark-published",
        action="store_true",
        help="In --dry-run mode, still record the topic in published_topics.json.",
    )
    parser.add_argument("-v", "--verbose", action="store_true", help="Enable debug logging.")
    return parser.parse_args(argv)


def main() -> None:
    args = parse_args()
    _configure_logging(args.verbose)
    try:
        sys.exit(run_pipeline(args))
    except Exception as exc:
        logger.error("Pipeline failed: %s", exc)
        sys.exit(1)


if __name__ == "__main__":
    main()
