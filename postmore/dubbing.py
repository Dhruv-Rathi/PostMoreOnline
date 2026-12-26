"""Validation and shaping for Sarvam Dubbing jobs.

Dubbing bills per source minute per target language and clones voices, so every request is
checked here before any money is spent: languages, voice choice, and the creator's consent.
"""

import math
from urllib.parse import urlparse

from .config import (
    DUB_API_CODES, DUB_EXPORTS, DUB_LANGUAGES, DUB_MAX_TARGETS, DUB_PRESET_VOICES, RUPEES_PER_DUB_MINUTE,
)


def validate(body: dict) -> dict:
    """Return a clean request dict or raise ValueError with a user-facing message."""
    name = body.get("name")
    name = " ".join(name.split())[:120] if isinstance(name, str) else ""
    source = body.get("source_language", "auto")
    if source != "auto" and source not in DUB_LANGUAGES:
        raise ValueError("Choose the language spoken in your recording")
    targets = body.get("targets")
    if not isinstance(targets, list) or not targets or not all(isinstance(t, str) for t in targets):
        raise ValueError("Choose at least one language to dub into")
    targets = list(dict.fromkeys(targets))
    if len(targets) > DUB_MAX_TARGETS:
        raise ValueError(f"Choose at most {DUB_MAX_TARGETS} languages per job")
    if any(t not in DUB_LANGUAGES for t in targets):
        raise ValueError("One of the target languages is not supported")
    if source in targets:
        raise ValueError("The target language must differ from the spoken language")
    exports = body.get("exports")
    if not isinstance(exports, list) or not exports or any(e not in DUB_EXPORTS for e in exports):
        raise ValueError("Choose at least one output: video, audio or subtitles")
    voice = body.get("voice", "clone")
    if voice != "clone" and voice not in DUB_PRESET_VOICES:
        raise ValueError("Unknown voice")
    speakers = body.get("speakers", 1)
    if voice == "clone" and not (isinstance(speakers, int) and not isinstance(speakers, bool) and (speakers == -1 or 1 <= speakers <= 10)):
        raise ValueError("Number of speakers must be 1 to 10, or -1 to detect automatically")
    if body.get("consent") is not True:
        raise ValueError("Please confirm you have the right to dub this recording")
    return {
        "name": name or "Untitled recording",
        "source": source,
        "targets": targets,
        "exports": list(dict.fromkeys(exports)),
        "voice": voice,
        "speakers": speakers if voice == "clone" else 1,
    }


def api_code(code: str) -> str:
    return DUB_API_CODES.get(code, code)


def from_api_code(code: str) -> str:
    reverse = {v: k for k, v in DUB_API_CODES.items()}
    return reverse.get(code, code)


def api_options(request: dict) -> dict:
    """Keyword arguments for client.dubbing.create()."""
    options = {
        "source_language_code": "auto" if request["source"] == "auto" else api_code(request["source"]),
        "target_language_codes": [api_code(t) for t in request["targets"]],
        "export_options": request["exports"],
        "num_speakers": request["speakers"],
        "job_name": request["name"],
        # editor_flow stays at its default (False): True doubles the price and is for the Studio editor.
    }
    if request["voice"] == "clone":
        options["voice_cloning"] = True
    else:
        options["voice_cloning"] = False
        options["voice_id"] = request["voice"]
    return options


def estimate_rupees(seconds: float, languages: int) -> float:
    """Sarvam bills per whole second of source media, times the number of target languages."""
    return round(math.ceil(max(0.0, seconds)) / 60 * RUPEES_PER_DUB_MINUTE * languages, 2)


def group_exports(entries: list[dict]) -> list[dict]:
    """One row per language with its finished downloads; only https links are passed on."""
    grouped: dict[str, dict] = {}
    for entry in entries:
        language = from_api_code(entry["language"])
        row = grouped.setdefault(language, {"language": language, "downloads": [], "pending": 0})
        url = entry.get("url") or ""
        if entry.get("status") == "completed" and urlparse(url).scheme == "https":
            row["downloads"].append({"type": entry["type"], "url": url})
        elif entry.get("status") != "completed":
            row["pending"] += 1
    return list(grouped.values())


def is_ready(status: str, languages: list[dict], targets: list[str]) -> bool:
    """True once there is nothing left to wait for.

    A job reads "completed" before its exports exist: the export list is empty for a while, then
    lists files as pending, then as completed. Waiting only for the status would show no downloads.
    """
    if status in ("failed", "deleted"):
        return True
    if status not in ("completed", "partial_failure"):
        return False
    if not languages or any(row["pending"] for row in languages):
        return False
    return status == "partial_failure" or len(languages) >= len(targets)
