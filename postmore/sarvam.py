"""Every Sarvam API call the app makes lives here.

Products used: Sarvam 105B chat, EmbeddingGemma 2 embeddings, Sarvam Prism decisions,
Saaras speech-to-text, Sarvam Translate / Mayura translation, language identification,
Bulbul text-to-speech, Document AI (Extract) and Dubbing.
"""

import json
import os
import re
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from functools import lru_cache

import httpx
import pydantic
from sarvamai import SarvamAI
from sarvamai.core.api_error import ApiError

from .config import SPEECH_LANGUAGES, load_env

CHAT_MODEL = "sarvam-105b"
EMBED_MODEL = "embeddinggemma-2"
DECISION_MODEL = "sarvam-prism"
STT_MODEL = "saaras:v4"
TTS_MODEL = "bulbul:v4-flash"
API_BASE = "https://api.sarvam.ai"


class SarvamError(Exception):
    """A failure whose message is safe to show to the user."""

    def __init__(self, message: str, status: int = 502):
        super().__init__(message)
        self.status = status


def _api_key() -> str:
    load_env()
    key = os.getenv("SARVAM_API_KEY")
    if not key:
        raise SarvamError("SARVAM_API_KEY is missing from .env", 500)
    return key


@lru_cache(maxsize=1)
def client() -> SarvamAI:
    return SarvamAI(api_subscription_key=_api_key())


def _translate_error(error: Exception) -> SarvamError:
    if isinstance(error, SarvamError):
        return error
    status = getattr(error, "status_code", None)
    if status == 402:
        return SarvamError("Sarvam credits are exhausted", 502)
    if status == 429:
        return SarvamError("Sarvam is rate-limiting requests; try again in a moment", 429)
    if status in (401, 403):
        return SarvamError("Sarvam rejected the API key", 502)
    if status == 422 or status == 400:
        return SarvamError("Sarvam could not process that input", 422)
    return SarvamError("Sarvam request failed")


def _guard(fn):
    def wrapper(*args, **kwargs):
        try:
            return fn(*args, **kwargs)
        except SarvamError:
            raise
        except (httpx.HTTPError, OSError):  # DNS failures, timeouts, dropped connections
            raise SarvamError("Could not reach Sarvam; check your internet connection and try again", 503) from None
        except (ApiError, ValueError, KeyError, IndexError, AttributeError) as error:
            raise _translate_error(error) from error

    wrapper.__name__ = fn.__name__
    wrapper.__doc__ = fn.__doc__
    return wrapper


# --- Chat (Sarvam 105B) -------------------------------------------------------------


@_guard
def chat(system: str, user: str, *, temperature: float = 0.7, effort: str = "none", max_tokens: int = 4096, json_mode: bool = False) -> str:
    """One chat turn with Sarvam 105B.

    The model counts its reasoning against max_tokens, so a reasoning run that hits the cap returns
    an empty answer (finish_reason="length"). Retry once with a larger budget instead of failing.
    """
    for attempt in range(2):
        response = client().chat.completions_v2(
            model=CHAT_MODEL,
            messages=[{"role": "system", "content": system}, {"role": "user", "content": user}],
            reasoning_effort=effort,
            temperature=temperature,
            max_tokens=max_tokens,
            **({"response_format": {"type": "json_object"}} if json_mode else {}),
        )
        choice = response.choices[0]
        text = (choice.message.content or "").strip()
        if text:
            return text
        if choice.finish_reason != "length":
            break
        max_tokens = min(max_tokens * 3, 32000)
    raise SarvamError("Sarvam returned an empty response; please try again")


def extract_json(text: str):
    """Pull the first JSON object out of a model reply, tolerating code fences and prose."""
    text = re.sub(r"^```(?:json)?\s*|\s*```$", "", text.strip(), flags=re.MULTILINE)
    start = text.find("{")
    if start == -1:
        raise SarvamError("Sarvam did not return structured data")
    decoder = json.JSONDecoder()
    try:
        value, _ = decoder.raw_decode(text[start:])
    except json.JSONDecodeError:
        raise SarvamError("Sarvam returned malformed structured data") from None
    return value


def chat_json(system: str, user: str, *, temperature: float = 0.6, max_tokens: int = 6000) -> dict:
    """Ask for a JSON object. Models occasionally emit malformed JSON, so retry before giving up."""
    last_error: SarvamError | None = None
    for _ in range(3):
        reply = chat(
            system + "\nReply with a single valid JSON object and nothing else.",
            user,
            temperature=temperature,
            effort="none",  # measured: ~10x faster than "low" with equally usable structured output
            max_tokens=max_tokens,
            json_mode=True,
        )
        try:
            value = extract_json(reply)
        except SarvamError as error:
            last_error = error
            continue
        if isinstance(value, dict):
            return value
        last_error = SarvamError("Sarvam returned unexpected structured data")
    raise last_error or SarvamError("Sarvam did not return structured data")


# --- Embeddings (EmbeddingGemma 2) --------------------------------------------------

_EMBED_CACHE: dict[str, list[float]] = {}


@_guard
def embed(texts: list[str], prefix: str) -> list[list[float]]:
    """Embed texts with a task prefix; vectors are unit length so dot product = cosine."""
    inputs = [f"{prefix}{text}" for text in texts]
    missing = list(dict.fromkeys(item for item in inputs if item not in _EMBED_CACHE))
    for start in range(0, len(missing), 48):
        batch = missing[start : start + 48]
        request = urllib.request.Request(
            f"{API_BASE}/v2/embeddings",
            data=json.dumps({"model": EMBED_MODEL, "input": batch}).encode(),
            headers={"api-subscription-key": _api_key(), "Content-Type": "application/json"},
        )
        try:
            with urllib.request.urlopen(request, timeout=20) as response:
                data = json.load(response)["data"]
        except urllib.error.HTTPError as error:
            raise _translate_error(type("E", (), {"status_code": error.code})()) from error
        for item, vector in zip(batch, sorted(data, key=lambda row: row["index"])):
            _EMBED_CACHE[item] = vector["embedding"]
    if len(_EMBED_CACHE) > 5000:
        _EMBED_CACHE.clear()
    return [_EMBED_CACHE[item] for item in inputs]


def dot(a: list[float], b: list[float]) -> float:
    return sum(x * y for x, y in zip(a, b))


# --- Decisions (Sarvam Prism) -------------------------------------------------------


@_guard
def decide(state, questions: dict):
    return client().decisions.create(model=DECISION_MODEL, state=state, questions=questions).answers


# --- Speech to text (Saaras) --------------------------------------------------------


@_guard
def transcribe(audio: bytes, codec: str, mode: str = "transcribe") -> dict:
    response = client().speech_to_text.transcribe(
        file=audio,
        model=STT_MODEL,
        mode=mode,
        language_code="unknown",
        input_audio_codec=codec,
    )
    if not response.transcript:
        raise SarvamError("No speech was detected in that recording", 422)
    return {"transcript": response.transcript, "language": getattr(response, "language_code", None)}


# --- Language identification, translation, transliteration -------------------------


@_guard
def identify_language(text: str) -> dict:
    response = client().text.identify_language(input=text[:1000])
    return {"language": response.language_code, "script": response.script_code}


def _chunks(text: str, limit: int) -> list[str]:
    """Pack paragraphs into chunks of at most `limit` characters, splitting long ones by sentence."""
    pieces: list[str] = []
    for paragraph in text.split("\n\n"):
        while len(paragraph) > limit:
            cut = max(paragraph.rfind(". ", 0, limit), paragraph.rfind("\n", 0, limit), paragraph.rfind(" ", 0, limit))
            cut = cut + 1 if cut > 0 else limit
            pieces.append(paragraph[:cut].strip())
            paragraph = paragraph[cut:].strip()
        pieces.append(paragraph)
    chunks: list[str] = []
    for piece in pieces:
        if chunks and len(chunks[-1]) + len(piece) + 2 <= limit:
            chunks[-1] += "\n\n" + piece
        else:
            chunks.append(piece)
    return [chunk for chunk in chunks if chunk.strip()]


@_guard
def translate(text: str, target: str, source: str = "en-IN") -> str:
    """Translate into a language code from config.LANGUAGES. 'hi-Latn' gives Hinglish."""
    if target == source:
        return text
    if target == "hi-Latn":
        model, limit = "mayura:v1", 1000
        extra = {"target_language_code": "hi-IN", "mode": "code-mixed", "output_script": "roman"}
    else:
        model, limit = "sarvam-translate:v1", 2000
        extra = {"target_language_code": target}
    pieces = _chunks(text, limit)

    def run(piece: str) -> str:
        response = client().text.translate(
            input=piece, source_language_code=source, model=model, **extra
        )
        if not response.translated_text:
            raise SarvamError("Sarvam returned an empty translation")
        return response.translated_text

    with ThreadPoolExecutor(max_workers=min(4, len(pieces)) or 1) as pool:
        return "\n\n".join(pool.map(run, pieces))


# --- Text to speech (Bulbul) ---------------------------------------------------------


@_guard
def speak(text: str, language: str) -> str:
    """Return base64 mp3 audio for text in a speakable language."""
    if language == "hi-Latn":
        language = "hi-IN"
    if language not in SPEECH_LANGUAGES:
        raise SarvamError("Speech is not available for that language", 422)
    response = client().text_to_speech.convert(
        text=text[:2500],
        language_code=language,
        model=TTS_MODEL,  # no speaker: bulbul:v4-flash picks its default voice for each language
        output_audio_codec="mp3",
    )
    if not response.audios:
        raise SarvamError("Sarvam returned no audio")
    return response.audios[0]


# --- Document AI (Extract) ---------------------------------------------------------

DOC_TERMINAL = {"completed", "partially_completed", "failed", "rejected"}


@_guard
def doc_extract_start(raw: bytes, filename: str, mime: str, schema: dict, language: str = "en-IN") -> str:
    """Start an Extract job and return its job id. Results arrive later via doc_status()."""
    import io

    job = client().doc_ai.extract(
        file=[(filename, io.BytesIO(raw), mime)],
        schema=json.dumps(schema),
        language=language,
        output_format="json",
    )
    return job.job_id


@_guard
def doc_status(job_id: str) -> dict:
    """Return {"status": pending|running|completed|failed, "result": dict|None}."""
    status = client().doc_ai.get_status(job_id=job_id).status
    if status not in DOC_TERMINAL:
        return {"status": "running", "result": None}
    if status == "failed" or status == "rejected":
        return {"status": "failed", "result": None}
    result = client().doc_ai.get_results(job_id=job_id).result
    return {"status": "completed", "result": result if isinstance(result, dict) else {}}


# --- Dubbing -----------------------------------------------------------------------

DUB_TERMINAL = {"completed", "partial_failure", "failed", "deleted"}


@_guard
def dub_create(**options) -> tuple[str, str]:
    """Create a dubbing job. Returns (job_id, signed upload_url)."""
    created = client().dubbing.create(**options)
    return created.data.job_id, created.data.upload_url


@_guard
def dub_upload(upload_url: str, file, content_type: str | None) -> None:
    """Send the media to the signed storage URL (never sends our API key there)."""
    response = client().dubbing.upload(upload_url, file, content_type=content_type)
    if response.status_code >= 300:
        raise SarvamError("Uploading the file to Sarvam failed; please try again")


@_guard
def dub_start(job_id: str) -> None:
    """Start a dubbing job.

    The docs and SDK say start() returns data.job_id, but the API actually replies
    {"project_id": ..., "task_submitted": true}, so the SDK raises a validation error even though
    the job started. We accept that specific reply, and otherwise confirm via live status.
    """
    try:
        client().dubbing.start(job_id=job_id)
        return
    except pydantic.ValidationError as error:
        replies = [item.get("input") for item in error.errors()]
        if not any(isinstance(r, dict) and r.get("task_submitted") is True for r in replies):
            if client().dubbing.get_live_status(job_id=job_id).data.status == "not_started":
                raise SarvamError("Dubbing could not be started") from None


@_guard
def dub_status(job_id: str) -> dict:
    live = client().dubbing.get_live_status(job_id=job_id).data
    result = {
        "status": live.status,
        "progress": live.progress or 0,
        "step": live.current_step_label or "",
        "error": live.error_message or "",
        "exports": [],
    }
    if live.status in ("completed", "partial_failure"):
        # limit defaults to 5, which silently truncates multi-language jobs
        entries = client().dubbing.get_export_status(job_id=job_id, limit=100).data.exports
        result["exports"] = [
            {
                "language": entry.target_language,
                "type": entry.export_type,
                "status": entry.status,
                "url": getattr(entry, "download_url", None),
            }
            for entry in entries
        ]
    return result
