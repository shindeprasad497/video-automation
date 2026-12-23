# video-automation

Automated Python pipeline that turns markdown notes from [`shindeprasad497/java-interview-preparation`](https://github.com/shindeprasad497/java-interview-preparation) into **3 daily interactive vertical videos (1080×1920, ≤ 2 min)** for **`@dev.vibecoder-ai`** — publishing automatically to **YouTube Shorts** (and **Instagram Reels** once IG credentials are configured).

## Schedule (GitHub Actions)
- **08:30 AM IST** (`0 3 * * *` UTC) — Morning deep dive
- **01:30 PM IST** (`0 8 * * *` UTC) — Lunch break interactive Quiz / Spot the Bug
- **07:30 PM IST** (`0 14 * * *` UTC) — Evening AI / Spring Boot 4 / Java 25–27 / System Design

## Pipeline Flow

```
java-interview-preparation/**/*.md   (12 topic folders, 267 topics)
        │
        ▼
  topic_picker.py       ──► Recursively scans folders, round-robins, tracks published_topics.json
        │
        ▼
  script_generator.py   ──► Gemini API (gemini-4-hydrogen -> 3.5-flash-lite -> 3.1-flash-lite fallback)
        │                   Dynamic length (35-115s, <= 2 min) + visual flow/steps/quiz/comparison + SEO
        ▼
  voice_generator.py    ──► edge-tts (en-IN-NeerjaNeural, -5%, +0Hz) MP3 + word timings + VTT/SRT
        │
        ├──► cover_generator.py    ──► 1080×1920 JPG thumbnail (dynamic format & duration pill)
        └──► video_renderer.py     ──► Interactive multi-stage MP4 (Hook → Flow/Steps → Live-Cursor IDE
        │                              → Quiz Countdown/Reveal → Trap vs Senior → CTA + waveform)
        │
        ├──► youtube_uploader.py   ──► YouTube Shorts (@dev.vibecoder-ai, Data API v3 OAuth2)
        └──► instagram_uploader.py ──► Instagram Reels (auto-skipped until IG secrets are added)
```

## Notes Repo Helper Tools
- **`topic_enhancer.py`** — Audit thin modules (`--audit`), preview/add trending Q&As (`--suggest-trending`), or expand existing files (`--enhance-file`).
- **`add_simple_explanations.py`** — Idempotently adds relatable `💡 Simple Explanation` analogies & `🌍 Real-World Use Case` callouts to new topics (`--all` or `--file`).

## Quickstart (`--dry-run`)

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\playwright.exe install chromium

Copy-Item .env.example .env
notepad .env   # add GEMINI_API_KEY

.\.venv\Scripts\python.exe topic_picker.py --stats
.\.venv\Scripts\python.exe main.py --dry-run --mode auto
```

Full setup instructions (Gemini key, Google Auth Platform YouTube OAuth, Instagram Graph API, GitHub Secrets, and cron schedule): **[SETUP.md](SETUP.md)**.
