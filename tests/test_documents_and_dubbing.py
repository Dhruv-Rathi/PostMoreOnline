import http.client
import io
import json
import os
import sqlite3
import sys
import tempfile
import threading
import unittest
import wave
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from postmore import db, documents, dubbing, media, points, sarvam, server  # noqa: E402


def wav(seconds: int) -> bytes:
    buffer = io.BytesIO()
    with wave.open(buffer, "wb") as out:
        out.setnchannels(1)
        out.setsampwidth(1)
        out.setframerate(8000)
        out.writeframes(b"\x80" * 8000 * seconds)
    return buffer.getvalue()


class DocumentRules(unittest.TestCase):
    def test_sniff_uses_bytes_not_the_filename(self):
        self.assertEqual(documents.sniff(b"%PDF-1.7 ...", "cv.exe")[0], "application/pdf")
        self.assertEqual(documents.sniff(b"\x89PNG\r\n\x1a\n..", "x.pdf")[0], "image/png")
        self.assertEqual(documents.sniff(b"\xff\xd8\xff\xe0..", "me.png")[0], "image/jpeg")
        self.assertIsNone(documents.sniff(b"MZ\x90\x00 an executable", "resume.pdf"))
        self.assertIsNone(documents.sniff(b"<html>", "resume.pdf"))

    def test_docx_needs_zip_bytes_and_docx_name(self):
        self.assertIsNotNone(documents.sniff(b"PK\x03\x04..", "cv.docx"))
        self.assertIsNone(documents.sniff(b"PK\x03\x04..", "data.zip"))

    def test_filename_is_sanitised(self):
        _, name = documents.sniff(b"%PDF", "../../etc/passwd; rm -rf.pdf")
        self.assertRegex(name, r"^[A-Za-z0-9_-]+\.pdf$")

    def test_to_profile_trims_and_formats(self):
        profile = documents.to_profile({
            "full_name": "  Meera   Iyer ", "primary_field": "UX design",
            "topics": ["fintech", "health apps", 7, "x" * 100, "extra", "more"], "expertise": "e" * 500,
            "background": ["Led onboarding redesign", "", "Spoke at UX India"],
        })
        self.assertEqual(profile["name"], "Meera Iyer")
        self.assertEqual(profile["interests"].split(", ")[:2], ["fintech", "health apps"])
        self.assertLessEqual(len(profile["interests"].split(", ")), 4)
        self.assertNotIn(",", documents.to_profile({"topics": ["accessible, multilingual"]})["interests"])
        self.assertEqual(len(profile["expertise"]), 200)
        self.assertEqual(profile["background"], "- Led onboarding redesign\n- Spoke at UX India")

    def test_to_profile_tolerates_garbage(self):
        self.assertEqual(set(documents.to_profile({"topics": "not a list", "background": None}).values()), {""})


class DubbingRules(unittest.TestCase):
    def good(self, **over):
        body = {"name": "Intro", "source_language": "en-IN", "targets": ["hi-IN", "ta-IN"], "exports": ["video", "srt"],
                "voice": "clone", "speakers": 1, "consent": True}
        body.update(over)
        return body

    def test_valid_request(self):
        request = dubbing.validate(self.good())
        options = dubbing.api_options(request)
        self.assertEqual(options["target_language_codes"], ["hi-IN", "ta-IN"])
        self.assertTrue(options["voice_cloning"])
        self.assertNotIn("voice_id", options)
        self.assertNotIn("editor_flow", options)  # True would double the price

    def test_consent_is_required(self):
        for value in (False, None, "yes", 1):
            with self.assertRaises(ValueError):
                dubbing.validate(self.good(consent=value))

    def test_rejects_bad_input(self):
        for bad in (
            self.good(targets=[]), self.good(targets=["xx-XX"]), self.good(targets=["en-IN"]),
            self.good(targets=["hi-IN", "ta-IN", "te-IN", "bn-IN"]), self.good(exports=["gif"]), self.good(exports=[]),
            self.good(source_language="klingon"), self.good(voice="nobody"), self.good(speakers=0), self.good(speakers=11),
            self.good(speakers=True),
        ):
            with self.assertRaises(ValueError, msg=str(bad)):
                dubbing.validate(bad)

    def test_preset_voice_turns_cloning_off(self):
        options = dubbing.api_options(dubbing.validate(self.good(voice="ishita", speakers=3)))
        self.assertFalse(options["voice_cloning"])
        self.assertEqual(options["voice_id"], "ishita")
        self.assertEqual(options["num_speakers"], 1)  # presets are single-speaker only

    def test_odia_uses_the_dubbing_api_code(self):
        options = dubbing.api_options(dubbing.validate(self.good(targets=["od-IN"])))
        self.assertEqual(options["target_language_codes"], ["or-IN"])

    def test_auto_source_allowed(self):
        self.assertEqual(dubbing.api_options(dubbing.validate(self.good(source_language="auto")))["source_language_code"], "auto")

    def test_cost_estimate_rounds_up_whole_seconds_per_language(self):
        self.assertEqual(dubbing.estimate_rupees(60, 1), 40.0)
        self.assertEqual(dubbing.estimate_rupees(60.2, 2), round(61 / 60 * 40 * 2, 2))
        self.assertEqual(dubbing.estimate_rupees(0, 3), 0.0)

    def test_group_exports_only_passes_finished_https_links(self):
        rows = dubbing.group_exports([
            {"language": "hi-IN", "type": "srt", "status": "completed", "url": "https://x/y.srt"},
            {"language": "hi-IN", "type": "audio", "status": "in_progress", "url": None},
            {"language": "or-IN", "type": "video", "status": "completed", "url": "javascript:alert(1)"},
            {"language": "ta-IN", "type": "video", "status": "completed", "url": "http://insecure/x"},
        ])
        by_language = {r["language"]: r for r in rows}
        self.assertEqual(by_language["hi-IN"]["downloads"], [{"type": "srt", "url": "https://x/y.srt"}])
        self.assertEqual(by_language["hi-IN"]["pending"], 1)
        self.assertEqual(by_language["od-IN"]["downloads"], [])  # or-IN mapped back to our code
        self.assertEqual(by_language["ta-IN"]["downloads"], [])


class FactGuard(unittest.TestCase):
    def test_flags_stock_backstory_the_creator_did_not_write(self):
        from postmore import content
        self.assertEqual(content.stock_backstory("I used to think miles mattered most.", "I run 4 days a week"), "i used to think")
        self.assertEqual(content.stock_backstory("Then I hit a wall.", "recovery matters"), "i hit a wall")

    def test_allows_the_phrase_when_the_creator_said_it(self):
        from postmore import content
        self.assertIsNone(content.stock_backstory("I used to think miles mattered most.", "Note: I used to think miles mattered most"))

    def test_plain_posts_pass(self):
        from postmore import content
        self.assertIsNone(content.stock_backstory("Recovery matters more than mileage. What is your routine?", ""))


class Readiness(unittest.TestCase):
    row = staticmethod(lambda pending=0: {"language": "hi-IN", "downloads": [], "pending": pending})

    def test_completed_with_no_exports_yet_is_not_ready(self):
        # Seen against the live API: "completed" with an empty export list for ~14 s.
        self.assertFalse(dubbing.is_ready("completed", [], ["hi-IN"]))

    def test_waits_for_pending_and_for_every_target_language(self):
        self.assertFalse(dubbing.is_ready("completed", [self.row(2)], ["hi-IN"]))
        self.assertFalse(dubbing.is_ready("completed", [self.row()], ["hi-IN", "ta-IN"]))
        self.assertTrue(dubbing.is_ready("completed", [self.row(), self.row()], ["hi-IN", "ta-IN"]))

    def test_partial_failure_is_ready_once_what_exists_is_done(self):
        self.assertTrue(dubbing.is_ready("partial_failure", [self.row()], ["hi-IN", "ta-IN"]))
        self.assertFalse(dubbing.is_ready("partial_failure", [], ["hi-IN", "ta-IN"]))

    def test_failed_and_running(self):
        self.assertTrue(dubbing.is_ready("failed", [], ["hi-IN"]))
        for status in ("queued", "in_progress", "not_started"):
            self.assertFalse(dubbing.is_ready(status, [], ["hi-IN"]))


class MigrationAndPoints(unittest.TestCase):
    def test_old_database_gains_background_column(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "old.db"
            conn = sqlite3.connect(path)
            conn.executescript("CREATE TABLE profiles (user_id INTEGER PRIMARY KEY, name TEXT NOT NULL DEFAULT '', field TEXT NOT NULL DEFAULT '');")
            conn.close()
            os.environ["POSTMORE_DB"] = str(path)
            try:
                db.init()
                db.init()  # idempotent
                with db.db() as conn:
                    columns = {r["name"] for r in conn.execute("PRAGMA table_info(profiles)")}
            finally:
                os.environ.pop("POSTMORE_DB")
        self.assertIn("background", columns)

    def test_manual_log_keeps_language_for_polyglot(self):
        from datetime import datetime, timedelta, timezone
        from postmore import auth
        with tempfile.TemporaryDirectory() as folder:
            os.environ["POSTMORE_DB"] = str(Path(folder) / "p.db")
            try:
                db.init()
                with db.db() as conn:
                    user = auth.create_guest(conn)
                    day = datetime(2026, 12, 21, 9, tzinfo=timezone.utc)
                    points.log_post(conn, user, platform="Instagram", url="", draft_id=None, tz_offset=0, now=day, language="en-IN")
                    result = points.log_post(conn, user, platform="Instagram", url="", draft_id=None, tz_offset=0,
                                             now=day + timedelta(days=1), language="hi-IN")
            finally:
                os.environ.pop("POSTMORE_DB")
        self.assertIn("polyglot", [b["code"] for b in result["new_badges"]])


class ServerFlows(unittest.TestCase):
    """Run the real HTTP server with Sarvam faked out, so nothing is billed."""

    @classmethod
    def setUpClass(cls):
        cls.dir = tempfile.TemporaryDirectory()
        os.environ["POSTMORE_DB"] = str(Path(cls.dir.name) / "srv.db")
        os.environ["POSTMORE_DUB_MAX_MB"] = "2"
        os.environ["POSTMORE_DUB_DAILY_LIMIT"] = "2"
        os.environ["POSTMORE_DUB_MAX_SECONDS"] = "30"
        cls.real_duration = media.duration
        media.duration = lambda path, stop_after: 13.0  # most tests upload random bytes, not real audio
        db.init()
        cls.calls = {"upload": [], "start": [], "create": [], "extract": []}
        cls.saved = {n: getattr(sarvam, n) for n in ("dub_create", "dub_upload", "dub_start", "dub_status", "doc_extract_start", "doc_status")}

        def create(**options):
            cls.calls["create"].append(options)
            return f"job-{len(cls.calls['create'])}", "https://upload.example/signed"

        def upload(url, file, content_type):
            cls.calls["upload"].append((url, len(file.read()), content_type))

        sarvam.dub_create = create
        sarvam.dub_upload = upload
        sarvam.dub_start = lambda job_id: cls.calls["start"].append(job_id)
        sarvam.dub_status = lambda job_id: {"status": "completed", "progress": 100, "step": "Completed", "error": "", "exports": [
            {"language": "hi-IN", "type": "srt", "status": "completed", "url": "https://files.example/a.srt"}]}
        sarvam.doc_extract_start = lambda raw, name, mime, schema: (cls.calls["extract"].append((len(raw), name, mime)) or "doc-1")
        sarvam.doc_status = lambda job_id: {"status": "completed", "result": {"full_name": "Meera Iyer", "primary_field": "UX design", "topics": ["fintech"], "expertise": "x", "background": ["Led a redesign"]}}

        cls.httpd = server.ThreadingHTTPServer(("127.0.0.1", 0), server.Handler)
        cls.port = cls.httpd.server_address[1]
        threading.Thread(target=cls.httpd.serve_forever, daemon=True).start()

    @classmethod
    def tearDownClass(cls):
        cls.httpd.shutdown()
        cls.httpd.server_close()
        media.duration = cls.real_duration
        for name, fn in cls.saved.items():
            setattr(sarvam, name, fn)
        for key in ("POSTMORE_DB", "POSTMORE_DUB_MAX_MB", "POSTMORE_DUB_DAILY_LIMIT", "POSTMORE_DUB_MAX_SECONDS"):
            os.environ.pop(key, None)
        cls.dir.cleanup()

    def request(self, method, path, body=None, *, cookie=None, ctype="application/json", raw=None, extra=None):
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=10)
        data = raw if raw is not None else (json.dumps(body).encode() if body is not None else None)
        headers = {"Content-Type": ctype} if data is not None else {}
        if cookie:
            headers["Cookie"] = cookie
        headers.update(extra or {})
        try:
            conn.request(method, path, data, headers)
            response = conn.getresponse()
            payload = json.loads(response.read() or b"{}")
            return response.status, payload, (response.getheader("Set-Cookie") or "").split(";")[0] or None
        finally:
            conn.close()

    def login(self, name):
        status, _, cookie = self.request("POST", "/api/start", {})
        self.assertEqual(status, 200)
        return cookie

    def dub_body(self, **over):
        body = {"name": "clip.mp3", "source_language": "en-IN", "targets": ["hi-IN"], "exports": ["srt"], "voice": "clone", "speakers": 1, "consent": True}
        body.update(over)
        return body

    def test_requires_a_session(self):
        for method, path in (("POST", "/api/dub/create"), ("GET", "/api/dubs"), ("POST", "/api/import-document"), ("GET", "/api/import-status?job=x")):
            self.assertEqual(self.request(method, path, {} if method == "POST" else None)[0], 401, path)

    def test_prompt_update_reaches_improve(self):
        cookie = self.login("prompt_update")
        saved_chat = sarvam.chat
        seen = {}

        def fake_chat(system, user, temperature):
            seen.update(system=system, user=user, temperature=temperature)
            return "Updated post"

        sarvam.chat = fake_chat
        try:
            status, out, _ = self.request("POST", "/api/improve", {
                "content": "Original post",
                "platform": "LinkedIn",
                "prompt": "Make it shorter",
            }, cookie=cookie)
        finally:
            sarvam.chat = saved_chat
        self.assertEqual(status, 200, out)
        self.assertEqual(out["content"], "Updated post")
        self.assertIn("Creator's additional instruction", seen["user"])
        self.assertIn("Make it shorter", seen["user"])

    def test_resume_import_round_trip_and_ownership(self):
        alice, mallory = self.login("alice_doc"), self.login("mallory_doc")
        status, out, _ = self.request("POST", "/api/import-document?name=cv.pdf", cookie=alice, ctype="application/pdf", raw=b"%PDF-1.4 fake")
        self.assertEqual(status, 200, out)
        self.assertEqual(self.request("GET", "/api/import-status?job=doc-1", cookie=mallory)[0], 404)  # not Mallory's job
        status, out, _ = self.request("GET", "/api/import-status?job=doc-1", cookie=alice)
        self.assertEqual((status, out["status"], out["profile"]["name"]), (200, "completed", "Meera Iyer"))
        self.assertEqual(out["profile"]["background"], "- Led a redesign")
        self.assertEqual(self.request("GET", "/api/import-status?job=doc-1", cookie=alice)[0], 404)  # single use

    def test_resume_import_rejects_non_documents(self):
        cookie = self.login("bob_doc")
        status, _, _ = self.request("POST", "/api/import-document?name=cv.pdf", cookie=cookie, ctype="application/pdf", raw=b"MZ not a pdf")
        self.assertEqual(status, 415)

    def test_dubbing_needs_consent_and_valid_input(self):
        cookie = self.login("carol_dub")
        before = len(self.calls["create"])
        self.assertEqual(self.request("POST", "/api/dub/create", self.dub_body(consent=False), cookie=cookie)[0], 400)
        self.assertEqual(self.request("POST", "/api/dub/create", self.dub_body(targets=["en-IN"]), cookie=cookie)[0], 400)
        self.assertEqual(len(self.calls["create"]), before)  # nothing reached Sarvam, so nothing was billed

    def test_dub_upload_streams_intact_and_starts_once(self):
        cookie = self.login("dave_dub")
        status, out, _ = self.request("POST", "/api/dub/create", self.dub_body(), cookie=cookie)
        self.assertEqual(status, 200, out)
        media = os.urandom(1_500_000)  # bigger than one 1 MiB read chunk
        before = len(self.calls["upload"])
        status, out, _ = self.request("POST", f"/api/dub/upload?dub={out['dub']}", cookie=cookie, ctype="audio/mpeg", raw=media)
        self.assertEqual(status, 200, out)
        self.assertEqual(self.calls["upload"][before], ("https://upload.example/signed", len(media), "audio/mpeg"))
        dub_id = out and self.request("GET", "/api/dubs", cookie=cookie)[1]["dubs"][0]["id"]
        self.assertEqual(self.request("POST", f"/api/dub/upload?dub={dub_id}", cookie=cookie, ctype="audio/mpeg", raw=b"again")[0], 400)  # no double start
        status, out, _ = self.request("GET", f"/api/dub/status?dub={dub_id}", cookie=cookie)
        self.assertEqual(out["languages"][0]["downloads"], [{"type": "srt", "url": "https://files.example/a.srt"}])

    def test_dub_jobs_are_private_to_their_owner(self):
        owner, other = self.login("erin_dub"), self.login("frank_dub")
        dub_id = self.request("POST", "/api/dub/create", self.dub_body(), cookie=owner)[1]["dub"]
        self.assertEqual(self.request("GET", f"/api/dub/status?dub={dub_id}", cookie=other)[0], 404)
        self.assertEqual(self.request("POST", f"/api/dub/upload?dub={dub_id}", cookie=other, ctype="audio/mpeg", raw=b"x")[0], 404)

    def test_daily_limit_stops_spending(self):
        cookie = self.login("gina_dub")
        for _ in range(2):
            self.assertEqual(self.start_dub(cookie)[0], 200)
        before = len(self.calls["create"])
        status, out, _ = self.request("POST", "/api/dub/create", self.dub_body(), cookie=cookie)
        self.assertEqual(status, 429)
        self.assertEqual(len(self.calls["create"]), before)

    def start_dub(self, cookie, raw=b"recording"):
        status, out, _ = self.request("POST", "/api/dub/create", self.dub_body(), cookie=cookie)
        if status != 200:
            return status, out
        return self.request("POST", f"/api/dub/upload?dub={out['dub']}", cookie=cookie, ctype="audio/wav", raw=raw)[:2]

    def test_app_wide_dub_limit_holds_across_visitors(self):
        os.environ["POSTMORE_DUB_TOTAL_DAILY_LIMIT"] = str(db.used("dub") + 1)
        try:
            self.assertEqual(self.start_dub(self.login("one"))[0], 200)
            started = len(self.calls["start"])
            self.assertEqual(self.start_dub(self.login("fresh cookies"))[0], 429)
            self.assertEqual(len(self.calls["start"]), started)
        finally:
            os.environ.pop("POSTMORE_DUB_TOTAL_DAILY_LIMIT")

    def test_long_or_unreadable_recordings_never_reach_sarvam(self):
        fake, media.duration = media.duration, type(self).real_duration
        try:
            cookie, before = self.login("len"), len(self.calls["upload"])
            self.assertEqual(self.start_dub(cookie, wav(40))[0], 422)
            self.assertEqual(self.start_dub(cookie, os.urandom(5000))[0], 422)
            self.assertEqual(len(self.calls["upload"]), before)
            self.assertEqual(self.start_dub(cookie, wav(5))[0], 200)
        finally:
            media.duration = fake

    def test_app_wide_ai_limit(self):
        cookie = self.login("ai")
        os.environ["POSTMORE_AI_TOTAL_DAILY_LIMIT"] = "0"
        try:
            status, out, _ = self.request("POST", "/api/coach", {"content": "hi"}, cookie=cookie)
        finally:
            os.environ.pop("POSTMORE_AI_TOTAL_DAILY_LIMIT")
        self.assertEqual(status, 429)
        self.assertIn("today", out["error"])

    def test_returning_visitor_keeps_their_session(self):
        cookie = self.login("back")
        name = self.request("GET", "/api/me", cookie=cookie)[1]["user"]["username"]
        self.assertIsNone(self.request("POST", "/api/start", {}, cookie=cookie)[2])  # no new cookie
        self.assertEqual(self.request("GET", "/api/me", cookie=cookie)[1]["user"]["username"], name)

    def test_hosted_app_accepts_its_own_hostname_only(self):
        self.assertEqual(self.request("GET", "/api/config", extra={"Host": "demo.fly.dev"})[0], 403)
        os.environ["FLY_APP_NAME"] = "demo"
        try:
            self.assertEqual(self.request("GET", "/api/config", extra={"Host": "demo.fly.dev"})[0], 200)
            self.assertEqual(self.request("GET", "/api/config", extra={"Host": "evil.fly.dev"})[0], 403)
        finally:
            os.environ.pop("FLY_APP_NAME")

    def test_upload_rejects_non_media_and_oversize(self):
        cookie = self.login("hank_dub")
        dub_id = self.request("POST", "/api/dub/create", self.dub_body(), cookie=cookie)[1]["dub"]
        self.assertEqual(self.request("POST", f"/api/dub/upload?dub={dub_id}", cookie=cookie, ctype="text/html", raw=b"<b>x</b>")[0], 415)
        try:
            status = self.request("POST", f"/api/dub/upload?dub={dub_id}", cookie=cookie, ctype="video/mp4", raw=os.urandom(2_500_000))[0]
            self.assertEqual(status, 413)
        except (ConnectionError, BrokenPipeError):
            pass  # the server may close the socket before the client finishes sending an oversized body


if __name__ == "__main__":
    unittest.main()
