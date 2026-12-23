"""Publish vertical MP4 + cover JPG to Instagram Reels via Instagram Graph API.

Temporarily hosts media as assets on a short-lived GitHub Release (since the Graph API
requires publicly reachable URLs) and deletes the release + git tag right after publishing.
"""

from __future__ import annotations

import logging
import os
import time
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path

import requests

from script_generator import VideoScript

logger = logging.getLogger(__name__)

DEFAULT_GRAPH_VERSION = "v22.0"


@dataclass
class TempGitHubRelease:
    repo: str
    token: str
    release_id: int
    tag_name: str
    video_url: str
    cover_url: str


def _github_headers(token: str) -> dict[str, str]:
    return {
        "Authorization": f"Bearer {token}",
        "Accept": "application/vnd.github+json",
        "X-GitHub-Api-Version": "2022-11-28",
    }


def _upload_release_asset(
    upload_url_template: str,
    file_path: Path,
    content_type: str,
    token: str,
) -> str:
    upload_url = upload_url_template.split("{", 1)[0]
    with file_path.open("rb") as fh:
        resp = requests.post(
            upload_url,
            params={"name": file_path.name},
            headers={
                "Authorization": f"Bearer {token}",
                "Content-Type": content_type,
                "Accept": "application/vnd.github+json",
            },
            data=fh,
            timeout=180,
        )
    resp.raise_for_status()
    return resp.json()["browser_download_url"]


def create_temp_github_release(video_path: Path, cover_path: Path) -> TempGitHubRelease:
    """Create a temporary GitHub Release containing MP4 & JPG so Instagram can fetch them."""
    repo = os.getenv("GITHUB_REPOSITORY")
    token = os.getenv("GITHUB_TOKEN") or os.getenv("GH_TOKEN")
    if not repo or not token:
        raise EnvironmentError(
            "GITHUB_REPOSITORY and GITHUB_TOKEN are required for temporary Instagram media hosting."
        )

    tag_name = f"tmp-reel-media-{datetime.now(timezone.utc).strftime('%Y%m%d-%H%M%S')}"
    create_resp = requests.post(
        f"https://api.github.com/repos/{repo}/releases",
        headers=_github_headers(token),
        json={
            "tag_name": tag_name,
            "name": f"Temporary Reel Media ({tag_name})",
            "body": "Ephemeral media hosting for Instagram Reels Graph API upload. Auto-deleted.",
            "draft": False,
            "prerelease": True,
        },
        timeout=30,
    )
    create_resp.raise_for_status()
    rel = create_resp.json()
    release_id = int(rel["id"])
    upload_url = rel["upload_url"]

    logger.info("Created temporary GitHub Release id=%d tag=%s", release_id, tag_name)
    try:
        video_url = _upload_release_asset(upload_url, video_path, "video/mp4", token)
        cover_url = _upload_release_asset(upload_url, cover_path, "image/jpeg", token)
    except Exception:
        # Clean up partial release immediately
        delete_temp_github_release(repo, token, release_id, tag_name)
        raise

    return TempGitHubRelease(
        repo=repo,
        token=token,
        release_id=release_id,
        tag_name=tag_name,
        video_url=video_url,
        cover_url=cover_url,
    )


def delete_temp_github_release(repo: str, token: str, release_id: int, tag_name: str) -> None:
    """Best-effort cleanup of the temporary GitHub Release and its tag."""
    headers = _github_headers(token)
    try:
        del_rel = requests.delete(
            f"https://api.github.com/repos/{repo}/releases/{release_id}",
            headers=headers,
            timeout=30,
        )
        if del_rel.status_code not in (200, 204, 404):
            logger.warning("Failed deleting temp release %d: %s %s", release_id, del_rel.status_code, del_rel.text)
        else:
            logger.info("Deleted temporary GitHub Release id=%d", release_id)
    except Exception as exc:
        logger.warning("Error deleting temp release %d: %s", release_id, exc)

    try:
        del_ref = requests.delete(
            f"https://api.github.com/repos/{repo}/git/refs/tags/{tag_name}",
            headers=headers,
            timeout=30,
        )
        if del_ref.status_code not in (200, 204, 404):
            logger.warning("Failed deleting temp tag %s: %s %s", tag_name, del_ref.status_code, del_ref.text)
        else:
            logger.info("Deleted temporary Git tag %s", tag_name)
    except Exception as exc:
        logger.warning("Error deleting temp tag %s: %s", tag_name, exc)


def _poll_container(
    base_url: str,
    creation_id: str,
    access_token: str,
    timeout_sec: int = 300,
    poll_interval_sec: int = 10,
) -> None:
    deadline = time.monotonic() + timeout_sec
    while time.monotonic() < deadline:
        resp = requests.get(
            f"{base_url}/{creation_id}",
            params={"fields": "status_code,status", "access_token": access_token},
            timeout=30,
        )
        resp.raise_for_status()
        payload = resp.json()
        status_code = payload.get("status_code", "UNKNOWN")
        logger.info("Instagram container %s status: %s", creation_id, status_code)

        if status_code == "FINISHED":
            return
        if status_code in ("ERROR", "EXPIRED"):
            raise RuntimeError(f"Instagram media processing failed: {payload}")
        time.sleep(poll_interval_sec)

    raise TimeoutError(f"Instagram media container {creation_id} did not finish within {timeout_sec}s.")


def upload_reel(
    video_path: Path,
    cover_path: Path,
    script: VideoScript,
    keep_temp_release: bool = False,
) -> dict[str, str]:
    """Create, poll, and publish an Instagram Reel via the Instagram Graph API."""
    ig_user_id = os.getenv("IG_USER_ID")
    access_token = os.getenv("IG_ACCESS_TOKEN")
    graph_version = os.getenv("IG_GRAPH_API_VERSION", DEFAULT_GRAPH_VERSION)

    if not ig_user_id or not access_token:
        raise EnvironmentError(
            "IG_USER_ID and IG_ACCESS_TOKEN must be set for Instagram Reels publishing."
        )

    base_url = f"https://graph.facebook.com/{graph_version}"
    caption = script.instagram_caption.strip()
    hashtags_line = " ".join(script.hashtags)
    if hashtags_line and "#" not in caption:
        caption = f"{caption}\n\n{hashtags_line}"

    temp_release = create_temp_github_release(video_path, cover_path)
    try:
        # Step 1: Create Reels container
        logger.info("Creating Instagram Reels media container for ig_user_id=%s", ig_user_id)
        create_resp = requests.post(
            f"{base_url}/{ig_user_id}/media",
            data={
                "media_type": "REELS",
                "video_url": temp_release.video_url,
                "cover_url": temp_release.cover_url,
                "caption": caption,
                "share_to_feed": "true",
                "access_token": access_token,
            },
            timeout=60,
        )
        create_resp.raise_for_status()
        creation_id = create_resp.json()["id"]
        logger.info("Instagram container created: creation_id=%s", creation_id)

        # Step 2: Poll until FINISHED
        _poll_container(base_url, creation_id, access_token)

        # Step 3: Publish Reel
        publish_resp = requests.post(
            f"{base_url}/{ig_user_id}/media_publish",
            data={
                "creation_id": creation_id,
                "access_token": access_token,
            },
            timeout=60,
        )
        publish_resp.raise_for_status()
        media_id = publish_resp.json()["id"]
        logger.info("Instagram Reel published successfully: media_id=%s", media_id)
        return {"media_id": media_id, "creation_id": creation_id}
    finally:
        if keep_temp_release:
            logger.info("Keeping temporary GitHub Release %s (--keep-temp-release).", temp_release.tag_name)
        else:
            delete_temp_github_release(
                temp_release.repo,
                temp_release.token,
                temp_release.release_id,
                temp_release.tag_name,
            )
