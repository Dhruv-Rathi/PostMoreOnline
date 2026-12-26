# PostMoreOnline

Build a personal brand without staring at a blank page. PostMoreOnline shows what's trending in *your* field, helps you turn it into posts in your own voice and language, helps you start trends of your own, and rewards you for showing up consistently.

## What it does

| Tab | What you get |
| --- | --- |
| **Radar** | Live trends for your field and interests (Google News, Hacker News, dev.to), ranked for you. Sarvam explains each theme, gives you an angle you can credibly take, and points out gaps nobody is covering. |
| **Create** | Dictate or type an idea → a post for LinkedIn, X, an X thread, Instagram or a short-video script. Score it, make it stronger, translate it into 11 Indian languages (or Hinglish), listen to it, and log it when you've posted. |
| **Start a trend** | Original trend concepts with a hashtag, repeatable format and a 7-day series, built from the gaps in today's conversation. |
| **Dub** | Upload a video or audio recording and Sarvam Dubbing translates it into up to 3 other Indian languages, keeping your own voice (or a preset voice). Download the dubbed video, audio and subtitles, then log each language you post in. |
| **Profile** | Your field, audience and voice. **Import your resume** (PDF, image or DOCX) and Document AI fills in your field, topics, expertise and a *Background* of real facts. Posts can use those facts and nothing else about you. |
| **Progress** | Points, streaks, weekly consistency, badges, a posting calendar and a leaderboard. |

### Points
+10 per post (max 2 scoring posts/day) · streak bonus (+2 × streak days, up to +14) · +20 for 3 posting days in a week, +30 more for 5 · +5 for a post the coach rates ≥ 4.0/5 · +5 for riding a Radar trend · +10 for launching your own trend.
Posts are self-reported, so the daily cap and one-draft/one-link-once rules keep it honest. The rules live in `postmore/points.py`.

## Sarvam products used

| Product | Used for |
| --- | --- |
| **Sarvam 105B** (`sarvam-105b`) | Post writing, trend insights, trend-starter concepts, rewrites |
| **EmbeddingGemma 2** (`/v2/embeddings`) | Ranking trends by similarity to your interests; merging near-duplicate headlines |
| **Sarvam Prism** (Decisions API) | The post coach (hook, specificity, call to action, human voice, 1–5 quality) and a **fact check** that catches drafts inventing backstory, results or methods you never gave |
| **Saaras v4** | Voice dictation in any Indian language; optionally straight to English or code-mixed |
| **Sarvam Translate / Mayura** | 11 languages, plus Hinglish in Roman script |
| **Language identification** | Detects the source language before translating |
| **Bulbul v4 Flash** | Listen to any post in its own language |
| **Document AI** (Extract) | Reads a resume into profile fields and background facts |
| **Dubbing** | Translates your recordings into other languages with your voice cloned |

Not used: the standalone Voice Cloning API and Voice Agents (Dubbing does its own voice cloning).

## Run

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
echo 'SARVAM_API_KEY=your-key-here' > .env      # .env is git-ignored
python app.py                                    # http://127.0.0.1:8000
```

No sign-up: each browser gets its own private session through a cookie, and data is stored in `data/postmore.db`. Clearing cookies starts over with a new profile.
Optional env vars: `PORT` (default 8000), `HOST` (default 127.0.0.1), `POSTMORE_DB`, `POSTMORE_ALLOWED_HOSTS` (comma-separated, only needed if you serve it from another hostname), and the spending limits below.

| Limit | Default | Applies to |
| --- | --- | --- |
| `POSTMORE_DUB_MAX_SECONDS` | 60 | Length of each recording |
| `POSTMORE_DUB_MAX_MB` | 100 | Size of each recording |
| `POSTMORE_DUB_DAILY_LIMIT` | 3 | Dubs per visitor per 24 h |
| `POSTMORE_DUB_TOTAL_DAILY_LIMIT` | 10 | Dubs for the whole app per UTC day (0 turns dubbing off) |
| `POSTMORE_AI_TOTAL_DAILY_LIMIT` | 3000 | AI requests for the whole app per UTC day |

## Deploy to Fly.io

App names are global. If `postmoreonline` is taken, change it in `fly.toml` and below.

```bash
brew install flyctl
fly auth signup                                          # or: fly auth login
fly apps create postmoreonline
fly volumes create data --size 1 --region sin --yes      # keeps the database across restarts
grep '^SARVAM_API_KEY=' .env | fly secrets import --stage
fly deploy --ha=false                                    # one machine, because the database is one file
```

The app is then live at `https://postmoreonline.fly.dev`. Use `fly logs` to watch it and `fly apps destroy postmoreonline` to remove it.

## Test

```bash
python -m unittest discover -s tests -v
```
Covers scoring, streaks, weekly bonuses, the daily cap, duplicate/forgery guards, visitor sessions, app-wide spending limits, resume parsing, dubbing validation and readiness, the fact-check guard, the database migration, and the dubbing upload path over real HTTP. Sarvam is faked in these tests, so they run offline and spend nothing.

## Layout

```
app.py             entry point
postmore/          server, auth (visitor sessions), media (recording length), db, sarvam (all API calls), trends, content (prompts), points, documents (resume import), dubbing
static/            index.html, app.css, app.js (no framework, no inline scripts; strict CSP)
tests/             unit tests
sarvam_chat.py     the original one-call quickstart script
```

## Notes
- Trends come from free, keyless public feeds. Sarvam has no live-web API, so it ranks and interprets what these feeds return; it doesn't discover trends itself.
- Visitors are anonymous, so per-visitor limits can be dodged by clearing cookies. The app-wide daily limits are what bound spending of your Sarvam credits.
- **Dubbing costs real money** (about ₹40 per minute of source media, per language). The UI shows an estimate before you start, requires a consent checkbox (voice cloning), and the server caps recording length, file size and jobs per day.
- **Privacy:** a resume you import is sent to Sarvam Document AI, which retains processed documents for about 8 days. We never store the file, only the profile fields you choose to save. Recordings you dub are sent to Sarvam too.
- **Honesty checks are probabilistic.** The fact-check (a Prism model check plus a guard for stock "I used to think…" openers) catches most invented backstory and methods, regenerates once, and flags what remains. It is not a guarantee, so the UI tells you to review before posting.
- The Dubbing SDK's `start()` call raises a parsing error even though the job starts (the API replies `{project_id, task_submitted}`, the SDK expects `data.job_id`). `postmore/sarvam.py` handles this; worth reporting to support@sarvam.ai.
