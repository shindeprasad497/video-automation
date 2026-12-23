# Daily Video Automation — Setup Guide (`@dev.vibecoder-ai`)

This standalone repository fetches markdown interview notes from **`shindeprasad497/java-interview-preparation`** (all 12 topic folders, 267+ topics), renders **3 daily interactive vertical videos (1080×1920, 9:16, dynamic length ≤ 2 min)**, and publishes them automatically to **YouTube Shorts** (and **Instagram Reels** once IG secrets are added).

> **Schedule (GitHub Actions):**
> - `0 3 * * *` UTC = **08:30 AM IST** (Morning Deep Dive)
> - `0 8 * * *` UTC = **01:30 PM IST** (Lunch Quiz / Spot the Bug)
> - `0 14 * * *` UTC = **07:30 PM IST** (Evening AI / System Design / Trending)

> **Gemini Model Note:**
> `gemini-2.5-flash` is deprecated in `google-genai >= 3.8.0`. The pipeline defaults to **`gemini-4-hydrogen`** with automatic failover to **`gemini-3.5-flash-lite`** and **`gemini-3.1-flash-lite`** on `503` high-demand spikes.

---

## 1. Prerequisites

- **Python 3.12+**
- **FFmpeg** on `PATH`
- **Playwright Chromium** (installed inside `.venv`)
- Local sibling checkout: `../java-interview-preparation` (or pass `--notes-dir` / set `NOTES_REPO_PATH`)
- Keys:
  1. `GEMINI_API_KEY` (Google AI Studio)
  2. YouTube Data API v3 OAuth2 Client ID, Client Secret, and Refresh Token
  3. *(Optional)* Instagram Graph API `IG_USER_ID` and `IG_ACCESS_TOKEN` — Instagram is **auto-skipped** cleanly until added.

---

## 2. Local Quickstart (`--dry-run`)

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\playwright.exe install chromium

Copy-Item .env.example .env
notepad .env   # set GEMINI_API_KEY

# Inspect parsed topics across all folders in ../java-interview-preparation
.\.venv\Scripts\python.exe topic_picker.py --stats

# Preview locally without uploading (modes: auto, standard, quiz_qa, trending)
.\.venv\Scripts\python.exe main.py --dry-run --mode auto
```

Outputs are saved inside `output/<timestamp>_<topic>/`:
- `video.mp4` — Interactive 1080×1920 MP4 (`yuv420p` H.264 + 44.1 kHz stereo AAC, ≤ 120s)
- `cover.jpg` — High-contrast 1080×1920 thumbnail with dynamic format & duration pill
- `voiceover.mp3` — `en-IN-NeerjaNeural` (`-5%`, `+0Hz`)
- `captions.srt` & `captions.vtt` — Word-synced caption files
- `seo.txt`, `script.json`, `summary.json` — Titles, descriptions, hashtags & visual beats

### Notes Repository Helper Scripts
```powershell
# Audit thin modules & topics missing code snippets
.\.venv\Scripts\python.exe topic_enhancer.py --audit

# Generate trending Q&As (preview first; add --apply to write)
.\.venv\Scripts\python.exe topic_enhancer.py --suggest-trending --count 5

# Idempotently add Simple Explanation + Real-World Use Case to new notes
.\.venv\Scripts\python.exe add_simple_explanations.py --all
```

---

## 3. Get Your Gemini API Key (`GEMINI_API_KEY`)

1. Open [Google AI Studio](https://aistudio.google.com/apikey).
2. Click **Create API key** and copy the value into `.env` and GitHub Secrets.

---

## 4. Get YouTube Data API v3 OAuth2 Credentials (**Google Auth Platform**)

1. Open [Google Cloud Console](https://console.cloud.google.com/) → create/select project `video-automation`.
2. Enable [YouTube Data API v3](https://console.cloud.google.com/apis/library/youtube.googleapis.com).
3. Open **Google Auth Platform** ([console.cloud.google.com/auth/overview](https://console.cloud.google.com/auth/overview)):
   - Click **Get started** → App name: `Video Automation`, Support email: your Gmail, Audience: **External** (or **Personal**), Contact email: your Gmail → **Create**.
   - **Data Access → Add or remove scopes** → manually add `https://www.googleapis.com/auth/youtube.upload` → **Update → Save**.
   - **Audience → Test users** → add the Gmail linked to your YouTube channel → **Save**.
   - *(Recommended to prevent 7-day token expiry)* Fill **Branding** (use your GitHub repo URL + `github.com` authorized domain), then click **Audience → Publish app**.
4. **Clients → + Create client** → Application type: **Desktop app** (leave *"Use this client for an AI-powered agent"* **unchecked**) → **Create**.
5. Copy **Client ID** (`YOUTUBE_CLIENT_ID`) and **Client Secret** (`YOUTUBE_CLIENT_SECRET`).
6. Run the one-time OAuth helper locally (using the downloaded JSON or pasted ID/secret) to print `YOUTUBE_REFRESH_TOKEN`.
7. **Make sure the Gmail has a YouTube channel created** (to avoid `youtubeSignupRequired`) and optionally verify your phone in **YouTube Studio → Settings → Channel → Feature eligibility → Intermediate features** to allow custom cover thumbnails via API.

---

## 5. Enable Instagram Reels (Optional — Auto-Skipped Until Configured)

1. Switch Instagram to a **Business or Creator** account linked to a **Facebook Page**.
2. Create a **Business** app on [Meta for Developers](https://developers.facebook.com/apps/).
3. Generate a token with `instagram_basic`, `instagram_content_publish`, `pages_show_list`, `pages_read_engagement`.
4. Exchange for a long-lived 60-day token (or use a **System User** token so it never expires).
5. Fetch `IG_USER_ID` from `/me/accounts?fields=name,instagram_business_account`.
6. Add `IG_USER_ID` and `IG_ACCESS_TOKEN` to GitHub Secrets — publishing enables automatically on the next run!

> `instagram_uploader.py` temporarily hosts `video.mp4` and `cover.jpg` on an ephemeral GitHub Release inside this **public** repo and deletes both the release and tag inside a `finally` block right after publishing.

---

## 6. GitHub Secrets & Variables

Open **`shindeprasad497/video-automation` → Settings → Secrets and variables → Actions**.

### Required Secrets (YouTube-only)
| Secret Name | Description |
| :--- | :--- |
| `GEMINI_API_KEY` | Google AI Studio API key |
| `YOUTUBE_CLIENT_ID` | Google Cloud OAuth2 Client ID |
| `YOUTUBE_CLIENT_SECRET` | Google Cloud OAuth2 Client Secret |
| `YOUTUBE_REFRESH_TOKEN` | OAuth2 refresh token for `youtube.upload` |

### Optional Secrets (for Instagram & Private Notes Repo)
| Secret Name | Description |
| :--- | :--- |
| `IG_USER_ID` | Instagram Business/Creator Account ID |
| `IG_ACCESS_TOKEN` | Long-lived Meta Graph API / System User token |
| `NOTES_REPO_TOKEN` | Only needed if `java-interview-preparation` is private |

### Optional Variables
| Variable Name | Default | Purpose |
| :--- | :--- | :--- |
| `NOTES_REPOSITORY` | `shindeprasad497/java-interview-preparation` | Source notes repo checked out into `notes/` |
| `GEMINI_MODEL` | `gemini-4-hydrogen` | Primary Gemini model (with automatic fallback) |
| `CHANNEL_HANDLE` | `@dev.vibecoder-ai` | Footer handle on video & cover |
| `YOUTUBE_PRIVACY_STATUS` | `public` | `public`, `unlisted`, or `private` |
| `ENABLE_YOUTUBE` | `true` | Toggle YouTube uploads |
| `ENABLE_INSTAGRAM` | `auto` | `auto` skips when IG secrets are absent |
| `VIDEO_FPS` | `30` | Frame rate (`24` for faster renders) |
| `TTS_VOICE` | `en-IN-NeerjaNeural` | `edge-tts` voice name |

---

## 7. Run Manually in GitHub Actions

1. Open **Actions → Daily Java Interview Video**.
2. Click **Run workflow** → choose `dry_run = true` and `mode` (`auto`, `standard`, `quiz_qa`, or `trending`).
3. Download the generated MP4, cover JPG, and `seo.txt` from **Artifacts**.
