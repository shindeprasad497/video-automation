# Daily Java Interview Video Automation — Setup Guide

This standalone repository automatically fetches markdown interview notes from **`shindeprasad497/java-interview-preparation`**, renders **2 daily 60-second vertical videos (1080×1920, 9:16)**, and publishes them to **YouTube Shorts** and **Instagram Reels** via GitHub Actions.

> **Schedule (GitHub Actions):**
> - `0 3 * * *` UTC = **08:30 AM IST**
> - `0 14 * * *` UTC = **07:30 PM IST**

> **Gemini Model Note:**
> `gemini-2.5-flash` is deprecated in the current `google-genai` SDK (`>= 3.8.0`). This pipeline defaults to **`gemini-4-hydrogen`** using the stable Interactions API (`client.interactions.create`). You can override it anytime via `GEMINI_MODEL`.

---

## 1. Prerequisites

- **Python 3.12+**
- **FFmpeg** on `PATH` (for MP4 muxing & duration probing)
- **Playwright Chromium** (installed inside `.venv`)
- Local sibling checkout: `../java-interview-preparation` (or pass `--notes-dir` / set `NOTES_REPO_PATH`)
- Accounts / keys:
  1. Gemini API key (`GEMINI_API_KEY`)
  2. Google Cloud OAuth2 credentials + Refresh Token for YouTube Data API v3
  3. Instagram Business or Creator account linked to a Facebook Page + Meta Graph API token

---

## 2. Local Quickstart (`--dry-run`)

```powershell
# 1. Create virtual environment & install dependencies
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\playwright.exe install chromium

# 2. Copy .env template and add your GEMINI_API_KEY
Copy-Item .env.example .env
notepad .env

# 3. Inspect parsed topics from ../java-interview-preparation
.\.venv\Scripts\python.exe topic_picker.py --stats

# 4. Generate your first video locally WITHOUT uploading
.\.venv\Scripts\python.exe main.py --dry-run
```

Outputs are saved inside `output/<timestamp>_<topic>/`:
- `video.mp4` — Animated 1080×1920 dark-IDE Short/Reel (`yuv420p` H.264 + 44.1 kHz stereo AAC)
- `cover.jpg` — High-contrast 1080×1920 thumbnail (`JAVA INTERVIEW • 1 MIN` pill)
- `voiceover.mp3` — `en-IN-NeerjaNeural` (`-5%` rate, `+0Hz` pitch)
- `captions.srt` & `captions.vtt` — Synced caption files
- `seo.txt` — YouTube title/description, Instagram caption, hashtags & full script
- `script.json` & `summary.json` — Structured metadata

---

## 3. Get Your Gemini API Key (`GEMINI_API_KEY`)

1. Open [Google AI Studio](https://aistudio.google.com/apikey).
2. Click **Create API key** and copy the value.
3. Add it locally to `.env` and in GitHub Secrets.

---

## 4. Get YouTube Data API v3 OAuth2 Credentials

1. Go to [Google Cloud Console](https://console.cloud.google.com/) and create/select a project.
2. Enable **YouTube Data API v3** (*APIs & Services → Library*).
3. Configure **OAuth consent screen**:
   - Publish to *Production* (or add yourself under *Test users* — note *Testing* refresh tokens expire after 7 days!).
   - Scope: `https://www.googleapis.com/auth/youtube.upload`.
4. *Credentials → Create Credentials → OAuth client ID* → Application type: **Desktop app**.
5. Run this one-time helper locally to print `YOUTUBE_REFRESH_TOKEN`:

```python
from google_auth_oauthlib.flow import InstalledAppFlow

CLIENT_ID = "YOUR_CLIENT_ID"
CLIENT_SECRET = "YOUR_CLIENT_SECRET"
SCOPES = ["https://www.googleapis.com/auth/youtube.upload"]

flow = InstalledAppFlow.from_client_config(
    {
        "installed": {
            "client_id": CLIENT_ID,
            "client_secret": CLIENT_SECRET,
            "auth_uri": "https://accounts.google.com/o/oauth2/auth",
            "token_uri": "https://oauth2.googleapis.com/token",
            "redirect_uris": ["http://localhost"],
        }
    },
    scopes=SCOPES,
)
creds = flow.run_local_server(port=0, access_type="offline", prompt="consent")
print("YOUTUBE_REFRESH_TOKEN =", creds.refresh_token)
```

---

## 5. Get Instagram Graph API Token & User ID

Requires an **Instagram Business or Creator account** connected to a **Facebook Page**.

1. Switch Instagram to a **Professional (Business or Creator)** account and link it to a Facebook Page.
2. Create a **Business** app on [Meta for Developers](https://developers.facebook.com/apps/).
3. Generate a token with:
   - `instagram_basic`
   - `instagram_content_publish`
   - `pages_show_list`
   - `pages_read_engagement`
4. Exchange the short-lived token for a 60-day token (or use a **System User** token in Business Manager so it never expires):
   ```
   GET https://graph.facebook.com/v22.0/oauth/access_token
     ?grant_type=fb_exchange_token
     &client_id={META_APP_ID}
     &client_secret={META_APP_SECRET}
     &fb_exchange_token={SHORT_LIVED_TOKEN}
   ```
5. Get `IG_USER_ID`:
   ```
   GET https://graph.facebook.com/v22.0/me/accounts?fields=name,instagram_business_account&access_token={TOKEN}
   ```

### Temporary Public Media Hosting (Public Repo Required)
Because Instagram's Graph API downloads MP4 and JPG from public URLs, `instagram_uploader.py`:
1. Creates an ephemeral GitHub Release (`tmp-reel-media-<timestamp>`) in **`shindeprasad497/video-automation`**.
2. Uploads `video.mp4` and `cover.jpg` as release assets.
3. Passes the public `browser_download_url` links to Instagram Graph API.
4. Deletes the temporary Release **and its Git tag** in a `finally` block right after publishing.

---

## 6. Configure GitHub Secrets & Variables

Go to **`shindeprasad497/video-automation` → Settings → Secrets and variables → Actions**.

### Required Secrets
| Secret Name | Description |
| :--- | :--- |
| `GEMINI_API_KEY` | Google AI Studio API key |
| `YOUTUBE_CLIENT_ID` | Google Cloud OAuth2 Client ID |
| `YOUTUBE_CLIENT_SECRET` | Google Cloud OAuth2 Client Secret |
| `YOUTUBE_REFRESH_TOKEN` | OAuth2 refresh token for `youtube.upload` |
| `IG_USER_ID` | Instagram Business/Creator Account ID |
| `IG_ACCESS_TOKEN` | Long-lived Meta Graph API / System User token |

*(Optional secret: `NOTES_REPO_TOKEN` — only needed if `java-interview-preparation` is private.)*

### Optional Variables
| Variable Name | Default | Purpose |
| :--- | :--- | :--- |
| `NOTES_REPOSITORY` | `shindeprasad497/java-interview-preparation` | Source notes repo checked out into `notes/` |
| `GEMINI_MODEL` | `gemini-4-hydrogen` | Override Gemini model |
| `CHANNEL_HANDLE` | `JAVA INTERVIEW PREP` | Footer handle on video & cover |
| `YOUTUBE_PRIVACY_STATUS` | `public` | `public`, `unlisted`, or `private` |
| `VIDEO_FPS` | `30` | Frame rate (`24` for faster CI renders) |
| `TTS_VOICE` | `en-IN-NeerjaNeural` | `edge-tts` voice name |

---

## 7. Run Manually in GitHub Actions

1. Open **Actions → Daily Java Interview Video**.
2. Click **Run workflow** with `dry_run = true` first.
3. Download the generated `video.mp4`, `cover.jpg`, and `seo.txt` from the workflow **Artifacts** section.
4. Once verified, let the twice-daily cron run automatically (or trigger with `dry_run = false`).
