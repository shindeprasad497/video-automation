"""Upload vertical MP4 videos to YouTube Shorts via YouTube Data API v3 (OAuth2 refresh token)."""

from __future__ import annotations

import logging
import os
import re
from pathlib import Path

from google.auth.transport.requests import Request
from google.oauth2.credentials import Credentials
from googleapiclient.discovery import build
from googleapiclient.http import MediaFileUpload

from script_generator import VideoScript

logger = logging.getLogger(__name__)

TOKEN_URI = "https://oauth2.googleapis.com/token"
SCOPES = ["https://www.googleapis.com/auth/youtube.upload"]


def _build_credentials() -> Credentials:
    client_id = os.getenv("YOUTUBE_CLIENT_ID")
    client_secret = os.getenv("YOUTUBE_CLIENT_SECRET")
    refresh_token = os.getenv("YOUTUBE_REFRESH_TOKEN")

    missing = [
        name
        for name, val in (
            ("YOUTUBE_CLIENT_ID", client_id),
            ("YOUTUBE_CLIENT_SECRET", client_secret),
            ("YOUTUBE_REFRESH_TOKEN", refresh_token),
        )
        if not val
    ]
    if missing:
        raise EnvironmentError(
            f"Missing YouTube OAuth environment variables: {', '.join(missing)}"
        )

    creds = Credentials(
        token=None,
        refresh_token=refresh_token,
        token_uri=TOKEN_URI,
        client_id=client_id,
        client_secret=client_secret,
        scopes=SCOPES,
    )
    creds.refresh(Request())
    return creds


def _hashtags_to_tags(hashtags: list[str]) -> list[str]:
    tags: list[str] = []
    for raw in hashtags:
        clean = re.sub(r"[^a-zA-Z0-9 ]", "", raw.lstrip("#")).strip()
        if clean and clean not in tags:
            tags.append(clean)
    return tags[:15]


def upload_short(
    video_path: Path,
    cover_path: Path | None,
    script: VideoScript,
    privacy_status: str | None = None,
) -> dict[str, str]:
    """Upload MP4 video as a YouTube Short and optionally attach the custom cover thumbnail."""
    creds = _build_credentials()
    youtube = build("youtube", "v3", credentials=creds, cache_discovery=False)

    title = script.youtube_title.strip()
    if "#shorts" not in title.lower():
        title = f"{title} #shorts"
    if len(title) > 100:
        title = title[:92].rstrip() + " #shorts"

    hashtags_line = " ".join(script.hashtags)
    description = script.youtube_description.strip()
    if hashtags_line and "#" not in description:
        description = f"{description}\n\n{hashtags_line}"

    privacy = privacy_status or os.getenv("YOUTUBE_PRIVACY_STATUS", "public")

    body = {
        "snippet": {
            "title": title,
            "description": description,
            "tags": _hashtags_to_tags(script.hashtags),
            "categoryId": "27",  # Education
        },
        "status": {
            "privacyStatus": privacy,
            "selfDeclaredMadeForKids": False,
        },
    }

    media = MediaFileUpload(
        str(video_path),
        mimetype="video/mp4",
        chunksize=8 * 1024 * 1024,
        resumable=True,
    )

    logger.info("Uploading YouTube Short: %r (privacy=%s)", title, privacy)
    request = youtube.videos().insert(part="snippet,status", body=body, media_body=media)

    response = None
    while response is None:
        status, response = request.next_chunk()
        if status:
            logger.info("YouTube upload progress: %.1f%%", status.progress() * 100)

    video_id = response["id"]
    shorts_url = f"https://youtube.com/shorts/{video_id}"
    logger.info("YouTube Short uploaded: %s", shorts_url)

    if cover_path and cover_path.exists():
        try:
            youtube.thumbnails().set(
                videoId=video_id,
                media_body=MediaFileUpload(str(cover_path), mimetype="image/jpeg"),
            ).execute()
            logger.info("Custom thumbnail uploaded for video_id=%s", video_id)
        except Exception as exc:
            logger.warning(
                "Could not set custom thumbnail for %s (channel verification may be required): %s",
                video_id,
                exc,
            )

    return {"video_id": video_id, "url": shorts_url}
