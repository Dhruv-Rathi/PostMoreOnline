"""HTTP server: JSON API under /api plus static files. Standard library only."""

import hashlib
import json
import mimetypes
import os
import tempfile
import threading
import time
from collections import defaultdict, deque
from http.cookies import SimpleCookie
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

from . import auth, content, db, documents, dubbing, media, points, sarvam, trends
from .config import (
    DUB_EXPORTS, DUB_LANGUAGES, DUB_MAX_TARGETS, DUB_PRESET_VOICES, LANGUAGES, PLATFORMS, POST_TYPES,
    RUPEES_PER_DUB_MINUTE, STATIC_DIR, TONES, VOICES, ai_total_daily_limit, dub_daily_limit, dub_max_bytes,
    dub_max_seconds, dub_total_daily_limit, load_env,
)

COOKIE = "pm_session"
MAX_JSON = 64_000
MAX_AUDIO = 5_000_000
SOURCES = {"manual", "trend", "starter"}
AUDIO_CODECS = {"webm": "webm", "ogg": "ogg", "wav": "wav", "mpeg": "mp3", "mp3": "mp3", "mp4": "mp4", "aac": "aac"}

CSP = (
    "default-src 'self'; script-src 'self'; style-src 'self'; img-src 'self' data:; "
    "media-src 'self' data: blob:; connect-src 'self'; frame-ancestors 'none'; base-uri 'none'; form-action 'self'"
)


class ApiError(Exception):
    def __init__(self, message: str, status: int = 400):
        super().__init__(message)
        self.status = status


class RateLimiter:
    def __init__(self):
        self.hits: dict[str, deque] = defaultdict(deque)
        self.lock = threading.Lock()

    def check(self, key: str, limit: int, window: int) -> None:
        now = time.time()
        with self.lock:
            hits = self.hits[key]
            while hits and hits[0] <= now - window:
                hits.popleft()
            if len(hits) >= limit:
                raise ApiError("Too many requests; please wait a moment", 429)
            hits.append(now)
            if len(self.hits) > 5000:
                self.hits.clear()


LIMITER = RateLimiter()
# Per-user memory of the last starter concepts, so a "start a trend" bonus needs a real concept.
LAST_CONCEPTS: dict[int, set[str]] = {}


class Request:
    def __init__(self, handler, user, query, body, raw):
        self.handler, self.user, self.query, self.body, self.raw = handler, user, query, body, raw

    def text(self, key: str, limit: int, *, required: bool = False, default: str = "") -> str:
        value = self.body.get(key, default)
        value = value.strip() if isinstance(value, str) else default
        if required and not value:
            raise ApiError(f"{key.replace('_', ' ').capitalize()} is required")
        if len(value) > limit:
            raise ApiError(f"{key.replace('_', ' ').capitalize()} is too long (max {limit} characters)")
        return value

    def choice(self, key: str, options, default: str) -> str:
        value = self.body.get(key, default)
        if value not in options:
            raise ApiError(f"Invalid {key.replace('_', ' ')}")
        return value

    @property
    def tz(self) -> int:
        source = self.body.get("tz_offset", self.query.get("tz"))
        return points.clamp_offset(source)


def profile_dict(row) -> dict:
    return {k: row[k] for k in ("name", "field", "interests", "expertise", "audience", "goal", "background", "voice", "language")}


def load_profile(user_id: int) -> dict:
    with db.db() as conn:
        return profile_dict(conn.execute("SELECT * FROM profiles WHERE user_id = ?", (user_id,)).fetchone())


def require_profile(user_id: int) -> dict:
    profile = load_profile(user_id)
    if not profile["field"]:
        raise ApiError("Set your field in Profile first so we know what to look for", 409)
    return profile


def radar_for(user_id: int, refresh: bool = False) -> dict:
    profile = require_profile(user_id)
    if refresh:
        interests = trends.interests_for(profile)
        key = "radar:" + hashlib.sha1("|".join(interests).lower().encode()).hexdigest()
        with trends._cache_lock:
            trends._cache.pop(key, None)
    try:
        return trends.build_radar(profile)
    except sarvam.SarvamError:
        raise
    except Exception as error:
        raise ApiError("Could not load trends right now", 502) from error


# --- handlers ---------------------------------------------------------------------------


def h_config(req):
    return {
        "languages": LANGUAGES,
        "platforms": list(PLATFORMS),
        "post_types": POST_TYPES,
        "tones": TONES,
        "voices": VOICES,
        "speech": sorted(code for code in LANGUAGES if code != "hi-Latn"),
        "dub": {
            "languages": DUB_LANGUAGES,
            "exports": DUB_EXPORTS,
            "voices": DUB_PRESET_VOICES,
            "max_targets": DUB_MAX_TARGETS,
            "max_mb": dub_max_bytes() // 1_000_000,
            "max_seconds": dub_max_seconds(),
            "daily_limit": dub_daily_limit(),
            "enabled": dub_total_daily_limit() > 0,
            "rupees_per_minute": RUPEES_PER_DUB_MINUTE,
        },
    }


def h_start(req):
    """Give a new visitor their own private session. Returning visitors keep the one they have."""
    with db.db() as conn:
        if auth.session_user(conn, req.handler.session_token()):
            return {"ok": True}
    LIMITER.check(f"start:{req.handler.client_ip()}", 200, 3600)
    with db.db() as conn:
        token = auth.create_session(conn, auth.create_guest(conn))
    secure = "; Secure" if req.handler.headers.get("X-Forwarded-Proto", "").lower() == "https" else ""
    req.handler.cookie = f"{COOKIE}={token}; Path=/; HttpOnly; SameSite=Lax; Max-Age={auth.SESSION_SECONDS}{secure}"
    return {"ok": True}


def h_me(req):
    with db.db() as conn:
        summary = points.progress(conn, req.user["id"], req.tz)
    return {
        "user": {"username": req.user["username"]},
        "profile": load_profile(req.user["id"]),
        "stats": {k: summary[k] for k in ("total_points", "level", "streak", "best_streak", "posted_today", "posts")},
    }


def h_profile(req):
    values = {
        "name": req.text("name", 60),
        "field": req.text("field", 80),
        "interests": req.text("interests", 200),
        "expertise": req.text("expertise", 200),
        "audience": req.text("audience", 120),
        "goal": req.text("goal", 200),
        "background": req.text("background", 1500),
        "voice": req.choice("voice", VOICES, VOICES[0]),
        "language": req.choice("language", LANGUAGES, "en-IN"),
    }
    with db.db() as conn:
        conn.execute(
            "UPDATE profiles SET name=:name, field=:field, interests=:interests, expertise=:expertise, "
            "audience=:audience, goal=:goal, background=:background, voice=:voice, language=:language WHERE user_id=:uid",
            {**values, "uid": req.user["id"]},
        )
    return {"profile": values}


def h_radar(req):
    return radar_for(req.user["id"], refresh=req.query.get("refresh") == "1")


def h_insights(req):
    profile = require_profile(req.user["id"])
    radar = radar_for(req.user["id"])
    if not radar["items"]:
        raise ApiError("No trends found yet for your interests", 404)
    key = f"insights:{req.user['id']}:{hashlib.sha1(json.dumps(profile, sort_keys=True).encode()).hexdigest()[:10]}:" + ",".join(
        i["id"] for i in radar["items"][:14]
    )
    return trends._cached(key, lambda: content.insights(profile, radar["items"]))


def h_start_trend(req):
    profile = require_profile(req.user["id"])
    radar = radar_for(req.user["id"])
    concepts = content.start_trends(profile, radar["items"])
    LAST_CONCEPTS[req.user["id"]] = {concept["name"] for concept in concepts}
    return {"concepts": concepts}


def h_generate(req):
    user_id = req.user["id"]
    profile = require_profile(user_id)
    idea = req.text("idea", 3000, required=True)
    post_type = req.choice("post_type", POST_TYPES, "Story")
    platform = req.choice("platform", PLATFORMS, "LinkedIn")
    tone = req.choice("tone", TONES, "Engaging")
    language = req.choice("language", LANGUAGES, "en-IN")
    source = req.choice("source", SOURCES, "manual")
    source_ref = req.text("source_ref", 200)
    context = ""
    if source == "trend":
        match = next((i for i in radar_for(user_id)["items"] if i["id"] == source_ref), None)
        if match is None:
            source, source_ref = "manual", ""  # not a real Radar item: no trend bonus
        else:
            context = f"{match['title']} (via {match['source']})"
    elif source == "starter" and source_ref not in LAST_CONCEPTS.get(user_id, set()):
        source, source_ref = "manual", ""
    english, fact_check = content.generate_checked(profile, idea, post_type, platform, tone, context)
    text = sarvam.translate(english, language) if language != "en-IN" else english
    with db.db() as conn:
        draft_id = conn.execute(
            "INSERT INTO drafts (user_id, idea, post_type, platform, tone, language, content, source, source_ref) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (user_id, idea, post_type, platform, tone, language, text, source, source_ref),
        ).lastrowid
    return {"draft_id": draft_id, "content": text, "language": language, "platform": platform, "source": source, "fact_check": fact_check}


def _owned_draft(conn, user_id, draft_id):
    if draft_id is None:
        return None
    row = conn.execute("SELECT * FROM drafts WHERE id = ? AND user_id = ?", (draft_id, user_id)).fetchone()
    if not row:
        raise ApiError("Draft not found", 404)
    return row


def _draft_id(req):
    value = req.body.get("draft_id")
    if value is None:
        return None
    if not isinstance(value, int):
        raise ApiError("Invalid draft id")
    return value


def h_coach(req):
    text = req.text("content", 4000, required=True)
    draft_id = _draft_id(req)
    result = content.coach(text)
    with db.db() as conn:
        if _owned_draft(conn, req.user["id"], draft_id):
            conn.execute(
                "UPDATE drafts SET content = ?, quality = ?, coach_json = ? WHERE id = ?",
                (text, result["quality"], json.dumps(result), draft_id),
            )
    return result


def h_improve(req):
    text = req.text("content", 4000, required=True)
    platform = req.choice("platform", PLATFORMS, "LinkedIn")
    failing = [x for x in req.body.get("failing", []) if isinstance(x, str)][:6]
    prompt = req.text("prompt", 800)
    draft_id = _draft_id(req)
    revised = content.improve(text, platform, failing, prompt)
    with db.db() as conn:
        if _owned_draft(conn, req.user["id"], draft_id):
            conn.execute("UPDATE drafts SET content = ?, quality = NULL WHERE id = ?", (revised, draft_id))
    return {"content": revised}


def h_translate(req):
    text = req.text("text", 4000, required=True)
    target = req.choice("target", LANGUAGES, "hi-IN")
    draft_id = _draft_id(req)
    try:
        detected = sarvam.identify_language(text)["language"]
    except sarvam.SarvamError:
        detected = None
    source = detected if detected in LANGUAGES and detected != "hi-Latn" else "en-IN"
    translated = sarvam.translate(text, target, source=source)
    with db.db() as conn:
        if _owned_draft(conn, req.user["id"], draft_id):
            conn.execute("UPDATE drafts SET content = ?, language = ? WHERE id = ?", (translated, target, draft_id))
    return {"translated": translated, "source_language": source, "language": target}


def h_speak(req):
    return {"audio": sarvam.speak(req.text("text", 2500, required=True), req.choice("language", LANGUAGES, "en-IN"))}


def h_transcribe(req):
    if not req.raw:
        raise ApiError("Audio is required")
    kind = req.handler.headers.get("Content-Type", "").lower()
    codec = next((value for key, value in AUDIO_CODECS.items() if key in kind), "webm")
    mode = req.query.get("mode", "transcribe")
    if mode not in {"transcribe", "translate", "codemix"}:
        raise ApiError("Invalid transcription mode")
    return sarvam.transcribe(req.raw, codec, mode)


def h_log_post(req):
    platform = req.choice("platform", PLATFORMS, "LinkedIn")
    try:
        with db.db() as conn:
            return points.log_post(
                conn, req.user["id"], platform=platform, url=req.text("url", 500),
                draft_id=_draft_id(req), tz_offset=req.tz, language=req.choice("language", LANGUAGES, "en-IN"),
            )
    except ValueError as error:
        raise ApiError(str(error)) from None


def h_progress(req):
    with db.db() as conn:
        return points.progress(conn, req.user["id"], req.tz)


def h_leaderboard(req):
    period = req.query.get("period", "week")
    with db.db() as conn:
        return {"period": period, "rows": points.leaderboard(conn, req.user["id"], "week" if period == "week" else "all")}


def h_drafts(req):
    with db.db() as conn:
        rows = conn.execute(
            "SELECT id, created_at, platform, language, content, quality, logged FROM drafts "
            "WHERE user_id = ? ORDER BY id DESC LIMIT 20", (req.user["id"],)
        ).fetchall()
    return {"drafts": [dict(r) for r in rows]}



# --- Document AI: import a resume into the profile ------------------------------------

# job id -> (user id, created). Lets a user poll only their own jobs; lost on restart, which is fine.
DOC_JOBS: dict[str, tuple[int, float]] = {}


def h_import_document(req):
    LIMITER.check(f"doc:{req.user['id']}", 6, 3600)
    found = documents.sniff(req.raw, req.query.get("name", "document")[:120])
    if not found:
        raise ApiError("Upload a PDF, PNG, JPG or DOCX file", 415)
    mime, filename = found
    job_id = sarvam.doc_extract_start(req.raw, filename, mime, documents.SCHEMA)
    now = time.time()
    for stale in [j for j, (_, made) in DOC_JOBS.items() if now - made > 3600]:
        del DOC_JOBS[stale]
    DOC_JOBS[job_id] = (req.user["id"], now)
    return {"job": job_id}


def h_import_status(req):
    job_id = req.query.get("job", "")
    owner = DOC_JOBS.get(job_id)
    if not owner or owner[0] != req.user["id"]:
        raise ApiError("Import not found", 404)
    status = sarvam.doc_status(job_id)
    if status["status"] == "completed":
        del DOC_JOBS[job_id]
        suggestions = documents.to_profile(status["result"])
        if not any(suggestions.values()):
            raise ApiError("We couldn't find profile details in that file", 422)
        return {"status": "completed", "profile": suggestions}
    if status["status"] == "failed":
        del DOC_JOBS[job_id]
        raise ApiError("Sarvam couldn't read that document", 422)
    return {"status": "running"}


# --- Dubbing --------------------------------------------------------------------------


def _owned_dub(conn, user_id, req_query):
    try:
        dub_id = int(req_query.get("dub", ""))
    except ValueError:
        raise ApiError("Dub job not found", 404) from None
    row = conn.execute("SELECT * FROM dubs WHERE id = ? AND user_id = ?", (dub_id, user_id)).fetchone()
    if not row:
        raise ApiError("Dub job not found", 404)
    return row


def _check_dub_allowance(user_id: int) -> None:
    if dub_total_daily_limit() <= 0:
        raise ApiError("Dubbing is turned off on this demo", 429)
    if db.used("dub") >= dub_total_daily_limit():
        raise ApiError("This demo has used all its dubbing for today. Please come back tomorrow.", 429)
    with db.db() as conn:
        recent = conn.execute(
            "SELECT COUNT(*) FROM dubs WHERE user_id = ? AND started = 1 AND created_at > datetime('now', '-1 day')", (user_id,)
        ).fetchone()[0]
    if recent >= dub_daily_limit():
        raise ApiError(f"Daily dubbing limit reached ({dub_daily_limit()} jobs per 24 hours)", 429)


def h_dub_create(req):
    try:
        request = dubbing.validate(req.body)
    except ValueError as error:
        raise ApiError(str(error)) from None
    _check_dub_allowance(req.user["id"])
    job_id, upload_url = sarvam.dub_create(**dubbing.api_options(request))
    with db.db() as conn:
        dub_id = conn.execute(
            "INSERT INTO dubs (user_id, job_id, name, source_language, targets, exports, upload_url) VALUES (?, ?, ?, ?, ?, ?, ?)",
            (req.user["id"], job_id, request["name"], request["source"], json.dumps(request["targets"]),
             json.dumps(request["exports"]), upload_url),
        ).lastrowid
    return {"dub": dub_id, "max_mb": dub_max_bytes() // 1_000_000}


def h_dub_upload(req):
    """Stream the recording to disk, check its length, send it to Sarvam's storage, then start the job."""
    with db.db() as conn:
        row = _owned_dub(conn, req.user["id"], req.query)
    if row["started"] or not row["upload_url"]:
        raise ApiError("This job already has its recording")
    _check_dub_allowance(req.user["id"])
    length = int(req.handler.headers.get("Content-Length") or 0)
    with tempfile.NamedTemporaryFile() as spool:  # a long video never sits in memory, and the file is deleted afterwards
        remaining = length
        while remaining > 0:
            chunk = req.handler.rfile.read(min(1 << 20, remaining))
            if not chunk:
                raise ApiError("The upload was interrupted; please try again")
            spool.write(chunk)
            remaining -= len(chunk)
        spool.flush()
        seconds = media.duration(spool.name, dub_max_seconds())
        if seconds is None:
            raise ApiError("We couldn't read that file as a recording with sound", 422)
        if seconds > dub_max_seconds() + 1:  # allow for rounding in the file's own length
            raise ApiError(f"That recording is longer than the {dub_max_seconds()}-second limit", 422)
        with open(spool.name, "rb") as recording:
            sarvam.dub_upload(row["upload_url"], recording, req.handler.headers.get("Content-Type"))
    # Starting the job is what costs money, so the app-wide allowance is taken right before it.
    if not db.take("dub", dub_total_daily_limit()):
        raise ApiError("This demo has used all its dubbing for today. Please come back tomorrow.", 429)
    sarvam.dub_start(row["job_id"])
    with db.db() as conn:
        conn.execute("UPDATE dubs SET started = 1, upload_url = '' WHERE id = ?", (row["id"],))
    return {"ok": True}


def h_dub_status(req):
    with db.db() as conn:
        row = _owned_dub(conn, req.user["id"], req.query)
    if not row["started"]:
        return {"status": "not_started", "progress": 0, "step": "Waiting for your recording", "error": "", "languages": [], "targets": [], "ready": False}
    status = sarvam.dub_status(row["job_id"])
    languages = dubbing.group_exports(status["exports"])
    targets = json.loads(row["targets"])
    return {
        "status": status["status"],
        "progress": status["progress"],
        "step": status["step"],
        "error": status["error"],
        "languages": languages,
        "targets": targets,
        "ready": dubbing.is_ready(status["status"], languages, targets),
    }


def h_dubs(req):
    with db.db() as conn:
        rows = conn.execute(
            "SELECT id, created_at, name, targets, started FROM dubs WHERE user_id = ? ORDER BY id DESC LIMIT 10",
            (req.user["id"],),
        ).fetchall()
    return {"dubs": [
        {"id": r["id"], "created_at": r["created_at"], "name": r["name"], "targets": json.loads(r["targets"]), "started": bool(r["started"])}
        for r in rows
    ]}


# method, path -> (handler, needs_session, body_kind, rate bucket)
ROUTES = {
    ("GET", "/api/config"): (h_config, False, None, None),
    ("POST", "/api/start"): (h_start, False, "json", None),
    ("GET", "/api/me"): (h_me, True, None, None),
    ("POST", "/api/profile"): (h_profile, True, "json", None),
    ("GET", "/api/radar"): (h_radar, True, None, "heavy"),
    ("POST", "/api/insights"): (h_insights, True, "json", "heavy"),
    ("POST", "/api/start-trend"): (h_start_trend, True, "json", "heavy"),
    ("POST", "/api/generate"): (h_generate, True, "json", "ai"),
    ("POST", "/api/coach"): (h_coach, True, "json", "ai"),
    ("POST", "/api/improve"): (h_improve, True, "json", "ai"),
    ("POST", "/api/translate"): (h_translate, True, "json", "ai"),
    ("POST", "/api/speak"): (h_speak, True, "json", "ai"),
    ("POST", "/api/transcribe"): (h_transcribe, True, "audio", "ai"),
    ("POST", "/api/import-document"): (h_import_document, True, "doc", "ai"),
    ("GET", "/api/import-status"): (h_import_status, True, None, None),
    ("POST", "/api/dub/create"): (h_dub_create, True, "json", "ai"),
    ("POST", "/api/dub/upload"): (h_dub_upload, True, "media", None),
    ("GET", "/api/dub/status"): (h_dub_status, True, None, None),
    ("GET", "/api/dubs"): (h_dubs, True, None, None),
    ("POST", "/api/log-post"): (h_log_post, True, "json", None),
    ("GET", "/api/progress"): (h_progress, True, None, None),
    ("GET", "/api/leaderboard"): (h_leaderboard, True, None, None),
    ("GET", "/api/drafts"): (h_drafts, True, None, None),
}
LIMITS = {"ai": (40, 60), "heavy": (12, 60)}


class Handler(BaseHTTPRequestHandler):
    server_version = "PostMoreOnline"
    sys_version = ""
    cookie: str | None = None
    timeout = 60  # drop connections that go silent

    # -- plumbing --
    def session_token(self):
        jar = SimpleCookie(self.headers.get("Cookie", ""))
        return jar[COOKIE].value if COOKIE in jar else None

    def client_ip(self) -> str:
        """The visitor's address. The proxy header is only trusted where Fly's proxy sets it."""
        forwarded = self.headers.get("Fly-Client-IP") if os.getenv("FLY_APP_NAME") else None
        return forwarded or self.client_address[0]

    def allowed_host(self) -> bool:
        host = (self.headers.get("Host") or "").lower()
        port = self.server.server_address[1]
        extra = {h.strip().lower() for h in os.getenv("POSTMORE_ALLOWED_HOSTS", "").split(",") if h.strip()}
        if os.getenv("FLY_APP_NAME"):  # set by Fly on every machine
            extra.add(f"{os.environ['FLY_APP_NAME']}.fly.dev")
        if os.getenv("RENDER_EXTERNAL_HOSTNAME"):  # set by Render
            extra.add(os.environ["RENDER_EXTERNAL_HOSTNAME"])
        return host in {f"127.0.0.1:{port}", f"localhost:{port}"} | extra

    def finish_response(self, status, body: bytes, content_type: str, extra=None):
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Content-Security-Policy", CSP)
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("Cache-Control", "no-store")
        if self.cookie:
            self.send_header("Set-Cookie", self.cookie)
        for key, value in (extra or {}).items():
            self.send_header(key, value)
        self.end_headers()
        self.wfile.write(body)

    def send_json(self, status: int, payload) -> None:
        self.finish_response(status, json.dumps(payload).encode(), "application/json")

    def serve_static(self, path: str) -> None:
        relative = "index.html" if path in ("/", "/index.html") else path.removeprefix("/static/").lstrip("/")
        target = (STATIC_DIR / relative).resolve()
        if STATIC_DIR.resolve() not in target.parents or not target.is_file():
            self.send_json(404, {"error": "Not found"})
            return
        kind = mimetypes.guess_type(target.name)[0] or "application/octet-stream"
        if kind.startswith("text/") or kind == "application/javascript":
            kind += "; charset=utf-8"
        self.finish_response(200, target.read_bytes(), kind)

    # -- dispatch --
    def dispatch(self, method: str) -> None:
        if not self.allowed_host():
            self.send_json(403, {"error": "Unexpected Host header"})
            return
        url = urlparse(self.path)
        query = {k: v[0] for k, v in parse_qs(url.query).items()}
        if method == "GET" and not url.path.startswith("/api/"):
            if url.path == "/" or url.path.startswith("/static/"):
                self.serve_static(url.path)
            else:
                self.send_json(404, {"error": "Not found"})
            return
        route = ROUTES.get((method, url.path))
        if not route:
            self.send_json(404, {"error": "Not found"})
            return
        handler, needs_session, body_kind, bucket = route
        try:
            user = None
            if needs_session:
                with db.db() as conn:
                    user = auth.session_user(conn, self.session_token())
                if not user:
                    raise ApiError("Your session has ended. Reload the page to continue.", 401)
            if bucket:
                limit, window = LIMITS[bucket]
                LIMITER.check(f"{bucket}:{user['id']}", limit, window)
                LIMITER.check(f"ip:{self.client_ip()}", 600, 3600)
                if not db.take("ai", ai_total_daily_limit()):
                    raise ApiError("This demo has reached its AI limit for today. Please come back tomorrow.", 429)
            body, raw = {}, b""
            if body_kind:
                length = int(self.headers.get("Content-Length") or 0)
                cap = {"json": MAX_JSON, "audio": MAX_AUDIO, "doc": documents.MAX_BYTES, "media": dub_max_bytes()}[body_kind]
                if length > cap:
                    raise ApiError(f"That file is too large (limit {cap // 1_000_000} MB)" if body_kind != "json" else "Request is too large", 413)
                kind = self.headers.get("Content-Type", "").lower()
                if body_kind == "media":
                    # The handler streams this body itself so a long video never has to fit in memory.
                    if length <= 0 or not kind.startswith(("video/", "audio/")):
                        raise ApiError("Upload a video or audio file", 415)
                else:
                    raw = self.rfile.read(length)
                if body_kind == "json":
                    if "application/json" not in kind:
                        raise ApiError("Expected JSON", 415)
                    try:
                        body = json.loads(raw or b"{}")
                    except json.JSONDecodeError:
                        raise ApiError("Invalid JSON") from None
                    if not isinstance(body, dict):
                        raise ApiError("Invalid JSON")
                elif body_kind == "audio" and not kind.startswith("audio/"):
                    raise ApiError("Expected audio", 415)
            self.send_json(200, handler(Request(self, user, query, body, raw)))
        except ApiError as error:
            self.send_json(error.status, {"error": str(error)})
        except sarvam.SarvamError as error:
            self.log_error("sarvam error on %s: %s (%s)", url.path, error, error.__cause__.__class__.__name__ if error.__cause__ else "-")
            self.send_json(error.status, {"error": str(error)})
        except ValueError:
            self.send_json(400, {"error": "Invalid request"})
        except Exception as error:  # never leak internals to the client
            self.log_error("unhandled %s on %s: %s", error.__class__.__name__, url.path, error)
            self.send_json(500, {"error": "Something went wrong"})

    def do_GET(self):
        self.dispatch("GET")

    def do_POST(self):
        self.dispatch("POST")


def main() -> None:
    load_env()
    db.init()
    host = os.getenv("HOST", "127.0.0.1")
    port = int(os.getenv("PORT", "8000"))
    server = ThreadingHTTPServer((host, port), Handler)
    server.daemon_threads = True
    print(f"PostMoreOnline running at http://{host}:{port}", flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nStopped")
