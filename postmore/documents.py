"""Import a resume or portfolio into profile suggestions with Sarvam Document AI (Extract).

Extract is literal: it returns what the document says, with no invented text. That matters for
a personal-brand tool, because everything we pull out becomes "facts the creator gave us" that
later posts may use. We ask only for professional details (never contact info) and the user
reviews everything before it is saved.
"""

import re

MAX_BYTES = 8_000_000

SCHEMA = {
    "type": "object",
    "properties": {
        "full_name": {"type": "string", "description": "The person's full name"},
        "primary_field": {
            "type": "string",
            "description": "The person's main professional field in at most 6 words, such as 'UX design' or 'pediatric nursing'",
        },
        "topics": {
            "type": "array",
            "description": "Up to 4 subject areas or industries this person works in (not software tool names), "
            "one short phrase each, taken from the document",
            "items": {"type": "string"},
        },
        "expertise": {
            "type": "string",
            "description": "One sentence summarising their expertise, using only facts stated in the document",
        },
        "background": {
            "type": "array",
            "description": "Up to 8 short factual statements about roles, projects, achievements, education or talks "
            "that are explicitly stated in the document. Do not include contact details.",
            "items": {"type": "string"},
        },
    },
}

_DOCX = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"


def sniff(raw: bytes, filename: str) -> tuple[str, str] | None:
    """Identify the file by its bytes (never trust the browser's Content-Type).

    Returns (mime, safe_filename) or None if the type is not supported.
    """
    if raw.startswith(b"%PDF"):
        mime, ext = "application/pdf", ".pdf"
    elif raw.startswith(b"\x89PNG\r\n\x1a\n"):
        mime, ext = "image/png", ".png"
    elif raw.startswith(b"\xff\xd8\xff"):
        mime, ext = "image/jpeg", ".jpg"
    elif raw.startswith(b"PK\x03\x04") and filename.lower().endswith(".docx"):
        mime, ext = _DOCX, ".docx"
    else:
        return None
    stem = re.sub(r"[^A-Za-z0-9_-]", "_", filename.rsplit(".", 1)[0])[:50] or "document"
    return mime, stem + ext


def _text(value, limit: int) -> str:
    return re.sub(r"\s+", " ", value).strip()[:limit] if isinstance(value, str) else ""


def _strings(value, limit: int) -> list[str]:
    """Only a real list of strings counts; a bare string must not be iterated character by character."""
    return [_text(item, limit) for item in value if isinstance(item, str)] if isinstance(value, list) else []


def to_profile(result: dict) -> dict:
    """Map an Extract result onto profile fields, trimmed to the profile's limits."""
    # The Radar splits interests on commas and uses at most 4, so keep each topic to one comma-free phrase.
    topics = [t.replace(",", " ") for t in _strings(result.get("topics"), 40)[:4]]
    background = _strings(result.get("background"), 220)
    return {
        "name": _text(result.get("full_name"), 60),
        "field": _text(result.get("primary_field"), 80),
        "interests": ", ".join(t for t in topics if t)[:200],
        "expertise": _text(result.get("expertise"), 200),
        "background": "\n".join(f"- {b}" for b in background if b)[:1500],
    }
