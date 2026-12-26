"""Paths, environment loading and the fixed option lists shared by the app."""

import os
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
STATIC_DIR = ROOT / "static"
DATA_DIR = ROOT / "data"


def load_env() -> None:
    """Load KEY=VALUE pairs from <project>/.env without overriding real env vars."""
    env_path = ROOT / ".env"
    if not env_path.exists():
        return
    for line in env_path.read_text().splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        key, separator, value = line.partition("=")
        if separator:
            os.environ.setdefault(key.strip(), value.strip().strip("\"'"))


def db_path() -> Path:
    return Path(os.getenv("POSTMORE_DB", DATA_DIR / "postmore.db"))


# Output languages. "hi-Latn" is Hinglish: Hindi written in Roman script.
LANGUAGES = {
    "en-IN": "English",
    "hi-IN": "Hindi",
    "hi-Latn": "Hinglish (Roman script)",
    "bn-IN": "Bengali",
    "gu-IN": "Gujarati",
    "kn-IN": "Kannada",
    "ml-IN": "Malayalam",
    "mr-IN": "Marathi",
    "od-IN": "Odia",
    "pa-IN": "Punjabi",
    "ta-IN": "Tamil",
    "te-IN": "Telugu",
}

# Languages Bulbul can speak.
SPEECH_LANGUAGES = {code for code in LANGUAGES if code != "hi-Latn"}

PLATFORMS = {
    "LinkedIn": "A LinkedIn post of 120-220 words. A one-line hook, short paragraphs, "
    "one clear insight, a closing question or call to action, then at most 4 hashtags.",
    "X": "A single X post of at most 270 characters, with one hook and at most 2 hashtags.",
    "X thread": "An X thread of 5-7 numbered posts. Each post is at most 270 characters. "
    "The first post is a strong hook; the last has a call to action.",
    "Instagram": "An Instagram caption: a hook line, 2-3 short paragraphs, a call to action, "
    "then 5-8 relevant hashtags.",
    "Short video script": "A 30-45 second spoken script (90-120 words) for Reels/Shorts/YouTube Shorts. "
    "Structure: HOOK (first 3 seconds), BODY, CTA. Add [on-screen text] cues in brackets.",
}

POST_TYPES = [
    "Story",
    "Tip / how-to",
    "Insight",
    "Hot take",
    "Behind the scenes",
    "Milestone",
    "Trend reaction",
]

TONES = ["Engaging", "Professional", "Casual", "Bold"]

VOICES = [
    "Clear and practical",
    "Curious and conversational",
    "Bold and opinionated",
    "Warm and thoughtful",
    "Playful and witty",
]


# --- Dubbing (Sarvam Content Studio) ---
# Languages we offer for dubbing. The API calls Odia "or-IN" here, but "od-IN" elsewhere.
DUB_LANGUAGES = {code: name for code, name in LANGUAGES.items() if code != "hi-Latn"}
DUB_API_CODES = {"od-IN": "or-IN"}
DUB_PRESET_VOICES = ["amit", "dev", "ishita", "kavya", "manan", "pooja", "priya", "rahul", "ratan", "ritu", "rohan", "shreya", "shubh", "simran", "sumit"]
DUB_EXPORTS = {"video": "Dubbed video", "audio": "Dubbed audio", "srt": "Subtitles (SRT)"}
DUB_MAX_TARGETS = 3
RUPEES_PER_DUB_MINUTE = 40  # Sarvam pay-as-you-go rate per source minute, per target language


def _env_int(name: str, default: int) -> int:
    try:
        return max(0, int(os.getenv(name, default)))
    except ValueError:
        return default


def dub_max_bytes() -> int:
    """Largest media file we accept for dubbing (protects disk and Sarvam credits)."""
    return _env_int("POSTMORE_DUB_MAX_MB", 100) * 1_000_000


def dub_max_seconds() -> int:
    """Longest recording we dub. Dubbing is billed by length, so this bounds the cost of a job."""
    return _env_int("POSTMORE_DUB_MAX_SECONDS", 60)


def dub_daily_limit() -> int:
    """Dubbing jobs one visitor may start per rolling 24 hours."""
    return _env_int("POSTMORE_DUB_DAILY_LIMIT", 3)


# Visitors are anonymous, so per-visitor limits can be dodged by clearing cookies.
# These two apply to the whole app and are what actually bounds spending.
def dub_total_daily_limit() -> int:
    """Dubbing jobs the whole app may start per UTC day. 0 turns dubbing off."""
    return _env_int("POSTMORE_DUB_TOTAL_DAILY_LIMIT", 10)


def ai_total_daily_limit() -> int:
    """AI requests the whole app may serve per UTC day."""
    return _env_int("POSTMORE_AI_TOTAL_DAILY_LIMIT", 3000)
