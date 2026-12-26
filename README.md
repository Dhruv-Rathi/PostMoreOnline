# PostMoreOnline

Build a personal brand without staring at a blank page. PostMoreOnline shows what's trending in *your* field, helps you turn it into posts in your own voice and language, helps you start trends of your own, and rewards you for showing up consistently.

## What it does

| Tab | What you get |
| --- | --- |
| **Radar** | Live trends for your field and interests (Google News, Hacker News, dev.to), ranked for you. Sarvam explains each theme, gives you an angle you can credibly take, and points out gaps nobody is covering. |
| **Create** | Dictate or type an idea → a post for LinkedIn, X, an X thread, Instagram or a short-video script. Score it, make it stronger, translate it into 11 Indian languages (or Hinglish), listen to it, and log it when you've posted. |
| **Start a trend** | Original trend concepts with a hashtag, repeatable format and a 7-day series, built from the gaps in today's conversation. |
| **Progress** | Points, streaks, weekly consistency, badges, a posting calendar and a leaderboard. |

### Points
+10 per post (max 2 scoring posts/day) · streak bonus (+2 × streak days, up to +14) · +20 for 3 posting days in a week, +30 more for 5 · +5 for a post the coach rates ≥ 4.0/5 · +5 for riding a Radar trend · +10 for launching your own trend.
Posts are self-reported, so the daily cap and one-draft/one-link-once rules keep it honest. The rules live in `postmore/points.py`.

## Sarvam products used

| Product | Used for |
| --- | --- |
| **Sarvam 105B** (`sarvam-105b`) | Post writing, trend insights, trend-starter concepts, rewrites |
| **EmbeddingGemma 2** (`/v2/embeddings`) | Ranking trends by similarity to your interests; merging near-duplicate headlines |
| **Sarvam Prism** (Decisions API) | The post coach (hook, specificity, call to action, human voice, 1–5 quality) and a **fact check** that catches drafts inventing details you never gave |
| **Saaras v4** | Voice dictation in any Indian language; optionally straight to English or code-mixed |
| **Sarvam Translate / Mayura** | 11 languages, plus Hinglish in Roman script |
| **Language identification** | Detects the source language before translating |
| **Bulbul v4 Flash** | Listen to any post in its own language |

Not yet used: Voice Cloning, Dubbing, Document AI, Voice Agents.

## Run

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
echo 'SARVAM_API_KEY=your-key-here' > .env      # .env is git-ignored
python app.py                                    # http://127.0.0.1:8000
```

Create an account in the browser (data is stored locally in `data/postmore.db`).
Optional env vars: `PORT` (default 8000), `HOST` (default 127.0.0.1), `POSTMORE_DB`, `POSTMORE_ALLOWED_HOSTS` (comma-separated, only needed if you serve it from another hostname).

## Test

```bash
python -m unittest discover -s tests -v
```
Covers the scoring rules, streaks, weekly bonuses, the daily cap, duplicate/forgery guards, and auth. These run offline and don't call Sarvam.

## Layout

```
app.py             entry point
postmore/          server, auth, db, sarvam (all API calls), trends, content (prompts), points
static/            index.html, app.css, app.js (no framework, no inline scripts; strict CSP)
tests/             unit tests
sarvam_chat.py     the original one-call quickstart script
```

## Notes
- Trends come from free, keyless public feeds. Sarvam has no live-web API, so it ranks and interprets what these feeds return; it doesn't discover trends itself.
- Every AI endpoint is login-protected and rate-limited per user to protect your Sarvam credits.
