# video-automation

Automated Python pipeline that turns markdown notes from [`shindeprasad497/java-interview-preparation`](https://github.com/shindeprasad497/java-interview-preparation) into **2 daily 60-second vertical videos (1080×1920, 9:16)** and publishes them to **YouTube Shorts** and **Instagram Reels**.

## Pipeline Flow

```
java-interview-preparation/*.md
        │
        ▼
  topic_picker.py       ──► Picks next unpublished topic (tracks published_topics.json)
        │
        ▼
  script_generator.py   ──► Gemini API (gemini-4-hydrogen) structured 60s script + Java snippet + SEO
        │
        ▼
  voice_generator.py    ──► edge-tts (en-IN-NeerjaNeural, -5%, +0Hz) MP3 + word timings + VTT/SRT
        │
        ├──► cover_generator.py    ──► 1080×1920 high-contrast JPG thumbnail
        └──► video_renderer.py     ──► Animated dark-IDE 1080×1920 H.264/AAC MP4 (Playwright + FFmpeg)
        │
        ├──► youtube_uploader.py   ──► YouTube Shorts (Data API v3, OAuth2 refresh token)
        └──► instagram_uploader.py ──► Instagram Reels (Graph API + ephemeral GitHub Release asset)
```

## Quickstart (`--dry-run`)

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\playwright.exe install chromium

Copy-Item .env.example .env
notepad .env   # add GEMINI_API_KEY

.\.venv\Scripts\python.exe topic_picker.py --stats
.\.venv\Scripts\python.exe main.py --dry-run
```

Full setup instructions (Gemini API key, YouTube OAuth refresh token, Instagram Graph API token, GitHub Secrets, and cron schedule): **[SETUP.md](SETUP.md)**.
