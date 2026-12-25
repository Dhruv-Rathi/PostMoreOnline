import json
import os
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlparse

from sarvamai import SarvamAI


def load_env() -> None:
    env_path = Path(".env")
    if not env_path.exists():
        return

    for line in env_path.read_text().splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        key, separator, value = line.partition("=")
        if separator:
            os.environ.setdefault(key.strip(), value.strip())


def get_client() -> SarvamAI:
    load_env()
    api_key = os.getenv("SARVAM_API_KEY")
    if not api_key:
        raise RuntimeError("SARVAM_API_KEY is missing from .env")
    return SarvamAI(api_subscription_key=api_key)


def generate_post(
    journey: str,
    platform: str,
    tone: str,
    post_type: str,
    profile: dict,
) -> str:
    client = get_client()
    response = client.chat.completions(
        model="sarvam-105b",
        messages=[
            {
                "role": "system",
                "content": (
                    "You are a personal-brand editor for developers. "
                    "Turn the supplied facts into a useful, specific social post. "
                    "Never invent achievements, credentials, or outcomes."
                ),
            },
            {
                "role": "user",
                "content": (
                    f"Create a {tone.lower()} {post_type.lower()} post for {platform}. "
                    "Use the developer's personal-brand profile to keep the post relevant "
                    "to their field and audience. Use a strong opening, one clear insight "
                    "or story, a specific takeaway, and a short call to action. "
                    "Add relevant hashtags. Do not invent facts.\n\n"
                    "Personal-brand profile:\n"
                    f"- Name: {profile['name'] or 'Not provided'}\n"
                    f"- Field: {profile['field']}\n"
                    f"- Expertise: {profile['expertise'] or 'Not provided'}\n"
                    f"- Audience: {profile['audience']}\n"
                    f"- Brand goal: {profile['goal'] or 'Not provided'}\n"
                    f"- Voice: {profile['voice'] or 'Not provided'}\n\n"
                    f"What to turn into a post:\n{journey}"
                ),
            },
        ],
        reasoning_effort="low",
        temperature=0.7,
        max_tokens=4096,
    )
    content = response.choices[0].message.content
    if not content:
        raise RuntimeError("Sarvam returned an empty response")
    return content


def transcribe_audio(audio: bytes, input_audio_codec: str) -> str:
    response = get_client().speech_to_text.transcribe(
        file=audio,
        model="saaras:v3",
        mode="transcribe",
        language_code="unknown",
        input_audio_codec=input_audio_codec,
    )
    if not response.transcript:
        raise RuntimeError("Sarvam returned an empty transcript")
    return response.transcript


def translate_text(text: str, target_language_code: str) -> str:
    response = get_client().text.translate(
        input=text,
        source_language_code="en-IN",
        target_language_code=target_language_code,
        model="sarvam-translate:v1",
    )
    if not response.translated_text:
        raise RuntimeError("Sarvam returned an empty translation")
    return response.translated_text


def speak_text(text: str, language_code: str) -> str:
    response = get_client().text_to_speech.convert(
        text=text,
        language_code=language_code,
        speaker="aditya",
        model="bulbul:v3",
        output_audio_codec="mp3",
    )
    if not response.audios:
        raise RuntimeError("Sarvam returned an empty audio response")
    return response.audios[0]


PAGE = """<!doctype html>
<html lang="en">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>BuildStory</title>
  <style>
    :root { font-family: system-ui, sans-serif; color: #16221b; background: #edf4ef; }
    * { box-sizing: border-box; }
    body { margin: 0; }
    main { max-width: 1060px; margin: 40px auto; padding: 0 20px; }
    h1 { margin-bottom: 8px; font-size: clamp(2rem, 5vw, 3.4rem); }
    h2 { margin-top: 0; }
    .subtitle { color: #526159; margin: 0 0 28px; max-width: 680px; line-height: 1.6; }
    .grid { display: grid; grid-template-columns: 1fr 1.15fr; gap: 20px; }
    .panel, .result { background: white; padding: 24px; border-radius: 16px; box-shadow: 0 8px 30px #17331f14; }
    .panel p { color: #526159; line-height: 1.5; }
    label { display: block; font-weight: 700; margin-top: 16px; }
    input, textarea, select, button { width: 100%; font: inherit; }
    input, textarea, select { margin-top: 7px; padding: 11px; border: 1px solid #b7c4bc; border-radius: 8px; }
    textarea { min-height: 150px; resize: vertical; }
    button { margin-top: 18px; padding: 12px; border: 0; border-radius: 8px; background: #197a50; color: white; font-weight: 700; cursor: pointer; }
    button:disabled { opacity: .65; cursor: wait; }
    button.secondary { background: #e2ece6; color: #17331f; }
    .status { min-height: 22px; margin: 10px 0 0; color: #197a50; font-weight: 700; }
    .result { margin-top: 20px; display: none; white-space: pre-wrap; line-height: 1.55; }
    .actions { display: flex; flex-wrap: wrap; gap: 10px; margin-top: 16px; }
    .actions button, .actions select { width: auto; margin: 0; padding: 9px 14px; }
    .translated { margin-top: 18px; padding-top: 18px; border-top: 1px solid #d7e1db; }
    audio { width: 100%; margin-top: 16px; }
    .error { color: #b42318; }
    @media (max-width: 760px) { .grid { grid-template-columns: 1fr; } main { margin: 24px auto; } }
  </style>
</head>
<body>
  <main>
    <h1>BuildStory</h1>
    <p class="subtitle">Turn your real work, lessons, and progress into a consistent personal brand—without staring at a blank post.</p>
    <div class="grid">
      <section class="panel">
        <h2>Your brand profile</h2>
        <p>Saved only in this browser and used to make every post more relevant to your field and audience.</p>
        <form id="profile-form">
          <label for="name">Name</label>
          <input id="name" name="name" placeholder="Your name">
          <label for="field">Field</label>
          <input id="field" name="field" required placeholder="e.g. frontend engineering, cybersecurity, product design">
          <label for="expertise">Expertise</label>
          <input id="expertise" name="expertise" placeholder="e.g. React, AI agents, cloud architecture">
          <label for="audience">Audience</label>
          <input id="audience" name="audience" required placeholder="e.g. early-career developers, startup founders">
          <label for="goal">Brand goal</label>
          <input id="goal" name="goal" placeholder="e.g. become known for practical AI engineering">
          <label for="voice">Voice</label>
          <select id="voice" name="voice">
            <option>Clear and practical</option>
            <option>Curious and conversational</option>
            <option>Bold and opinionated</option>
            <option>Warm and thoughtful</option>
          </select>
          <button type="submit">Save profile</button>
          <p id="profile-status" class="status" aria-live="polite"></p>
        </form>
      </section>
      <section class="panel">
        <h2>Create a post</h2>
        <form id="post-form">
          <label for="journey">What do you want to share?</label>
          <textarea id="journey" name="journey" required placeholder="Describe a project, insight, lesson, milestone, or challenge. Include the facts you want to share."></textarea>
          <button id="dictate-button" class="secondary" type="button">Dictate journey</button>
          <p id="dictate-status" class="status" aria-live="polite"></p>
          <label for="post_type">Post type</label>
          <select id="post_type" name="post_type">
            <option>Build update</option>
            <option>Insight</option>
            <option>Lesson learned</option>
            <option>Milestone</option>
            <option>Career reflection</option>
          </select>
          <label for="platform">Platform</label>
          <select id="platform" name="platform">
            <option>LinkedIn</option>
            <option>X</option>
            <option>General</option>
          </select>
          <label for="tone">Tone</label>
          <select id="tone" name="tone">
            <option>Engaging</option>
            <option>Professional</option>
            <option>Casual</option>
          </select>
          <label for="target_language">Translate to</label>
          <select id="target_language" name="target_language">
            <option value="hi-IN">Hindi</option>
            <option value="en-IN">English</option>
          </select>
          <button type="submit">Generate post</button>
        </form>
      </section>
    </div>
    <section id="result" class="result" aria-live="polite"></section>
  </main>
  <script>
    const profileForm = document.querySelector("#profile-form");
    const postForm = document.querySelector("#post-form");
    const result = document.querySelector("#result");
    const profileStatus = document.querySelector("#profile-status");
    const dictateButton = document.querySelector("#dictate-button");
    const dictateStatus = document.querySelector("#dictate-status");
    let recorder = null;
    let chunks = [];
    let currentPost = "";
    let currentLanguage = "en-IN";

    function readProfile() {
      return Object.fromEntries(new FormData(profileForm).entries());
    }

    function loadProfile() {
      const saved = localStorage.getItem("buildstory-profile");
      if (!saved) return;
      try {
        const profile = JSON.parse(saved);
        for (const [key, value] of Object.entries(profile)) {
          if (profileForm.elements[key]) profileForm.elements[key].value = value;
        }
      } catch (error) {
        localStorage.removeItem("buildstory-profile");
      }
    }

    function showPost(post) {
      currentPost = post;
      currentLanguage = "en-IN";
      result.textContent = post;
      const actions = document.createElement("div");
      actions.className = "actions";
      const copyButton = document.createElement("button");
      copyButton.textContent = "Copy post";
      const translateButton = document.createElement("button");
      translateButton.textContent = "Translate";
      const listenButton = document.createElement("button");
      listenButton.textContent = "Listen";
      actions.append(copyButton, translateButton, listenButton);

      const translated = document.createElement("section");
      translated.className = "translated";
      translated.style.display = "none";
      const audio = document.createElement("audio");
      audio.controls = true;

      copyButton.addEventListener("click", () => navigator.clipboard.writeText(currentPost));
      translateButton.addEventListener("click", async () => {
        translateButton.disabled = true;
        try {
          const targetLanguage = postForm.elements.target_language.value;
          const response = await fetch("/translate", {
            method: "POST",
            headers: {"Content-Type": "application/json"},
            body: JSON.stringify({text: currentPost, target_language_code: targetLanguage})
          });
          const data = await response.json();
          if (!response.ok) throw new Error(data.error || "Translation failed");
          currentPost = data.translated_text;
          currentLanguage = targetLanguage;
          translated.className = "translated";
          translated.style.display = "block";
          translated.textContent = data.translated_text;
          copyButton.textContent = "Copy translated post";
        } catch (error) {
          translated.className = "translated error";
          translated.style.display = "block";
          translated.textContent = error.message;
        } finally {
          translateButton.disabled = false;
        }
      });
      listenButton.addEventListener("click", async () => {
        listenButton.disabled = true;
        try {
          const response = await fetch("/speak", {
            method: "POST",
            headers: {"Content-Type": "application/json"},
            body: JSON.stringify({text: currentPost, language_code: currentLanguage})
          });
          const data = await response.json();
          if (!response.ok) throw new Error(data.error || "Speech generation failed");
          audio.src = "data:audio/mp3;base64," + data.audio;
          audio.load();
          audio.play();
        } catch (error) {
          translated.className = "translated error";
          translated.style.display = "block";
          translated.textContent = error.message;
        } finally {
          listenButton.disabled = false;
        }
      });

      result.append(actions, translated, audio);
    }

    profileForm.addEventListener("submit", (event) => {
      event.preventDefault();
      localStorage.setItem("buildstory-profile", JSON.stringify(readProfile()));
      profileStatus.textContent = "Profile saved in this browser.";
    });

    dictateButton.addEventListener("click", async () => {
      if (recorder && recorder.state === "recording") {
        recorder.stop();
        return;
      }
      if (!navigator.mediaDevices || !window.MediaRecorder) {
        dictateStatus.textContent = "Audio dictation is not supported by this browser.";
        return;
      }
      try {
        const stream = await navigator.mediaDevices.getUserMedia({audio: true});
        const options = MediaRecorder.isTypeSupported("audio/webm;codecs=opus")
          ? {mimeType: "audio/webm;codecs=opus"}
          : undefined;
        recorder = new MediaRecorder(stream, options);
        chunks = [];
        recorder.addEventListener("dataavailable", (event) => {
          if (event.data.size) chunks.push(event.data);
        });
        recorder.addEventListener("stop", async () => {
          stream.getTracks().forEach((track) => track.stop());
          dictateButton.textContent = "Transcribing...";
          dictateStatus.textContent = "Transcribing your recording...";
          try {
            const blob = new Blob(chunks, {type: recorder.mimeType || "audio/webm"});
            const response = await fetch("/transcribe", {
              method: "POST",
              headers: {"Content-Type": blob.type},
              body: blob
            });
            const data = await response.json();
            if (!response.ok) throw new Error(data.error || "Transcription failed");
            postForm.elements.journey.value = data.transcript;
            dictateStatus.textContent = "Transcript added to your journey.";
          } catch (error) {
            dictateStatus.textContent = error.message;
          } finally {
            dictateButton.textContent = "Dictate journey";
          }
        });
        recorder.start();
        dictateButton.textContent = "Stop recording";
        dictateStatus.textContent = "Recording...";
      } catch (error) {
        dictateStatus.textContent = error.message;
      }
    });

    postForm.addEventListener("submit", async (event) => {
      event.preventDefault();
      if (!profileForm.reportValidity()) {
        profileStatus.textContent = "Complete your field and audience before generating.";
        return;
      }
      const button = postForm.querySelector("button[type='submit']");
      button.disabled = true;
      button.textContent = "Generating...";
      result.className = "result";
      result.style.display = "block";
      result.textContent = "Creating your post...";
      try {
        const response = await fetch("/generate", {
          method: "POST",
          headers: {"Content-Type": "application/json"},
          body: JSON.stringify({
            journey: postForm.elements.journey.value,
            post_type: postForm.elements.post_type.value,
            platform: postForm.elements.platform.value,
            tone: postForm.elements.tone.value,
            profile: readProfile()
          })
        });
        const data = await response.json();
        if (!response.ok) throw new Error(data.error || "Generation failed");
        showPost(data.post);
      } catch (error) {
        result.className = "result error";
        result.textContent = error.message;
      } finally {
        button.disabled = false;
        button.textContent = "Generate post";
      }
    });

    loadProfile();
  </script>
</body>
</html>
"""


class Handler(BaseHTTPRequestHandler):
    def send_json(self, status: int, payload: dict) -> None:
        body = json.dumps(payload).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self) -> None:
        if urlparse(self.path).path != "/":
            self.send_error(404)
            return
        body = PAGE.encode()
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def read_json(self, limit: int = 20_000) -> dict | None:
        try:
            length = int(self.headers.get("Content-Length", "0"))
            if length > limit:
                self.send_json(413, {"error": "Request is too large"})
                return None
            request = json.loads(self.rfile.read(length))
        except (json.JSONDecodeError, ValueError):
            self.send_json(400, {"error": "Invalid JSON"})
            return None
        if not isinstance(request, dict):
            self.send_json(400, {"error": "Invalid JSON"})
            return None
        return request

    def handle_generate(self) -> None:
        request = self.read_json()
        if request is None:
            return
        journey = request.get("journey", "").strip()
        platform = request.get("platform", "General")
        tone = request.get("tone", "Engaging")
        post_type = request.get("post_type", "Build update")
        profile = request.get("profile")
        if not journey:
            self.send_json(400, {"error": "Journey is required"})
            return
        if platform not in {"LinkedIn", "X", "General"}:
            self.send_json(400, {"error": "Invalid platform"})
            return
        if tone not in {"Engaging", "Professional", "Casual"}:
            self.send_json(400, {"error": "Invalid tone"})
            return
        if post_type not in {
            "Build update",
            "Insight",
            "Lesson learned",
            "Milestone",
            "Career reflection",
        }:
            self.send_json(400, {"error": "Invalid post type"})
            return
        if not isinstance(profile, dict):
            self.send_json(400, {"error": "Personal brand profile is required"})
            return

        def clean(value) -> str:
            return value.strip() if isinstance(value, str) else ""

        profile = {
            "name": clean(profile.get("name")),
            "field": clean(profile.get("field")),
            "expertise": clean(profile.get("expertise")),
            "audience": clean(profile.get("audience")),
            "goal": clean(profile.get("goal")),
            "voice": clean(profile.get("voice")),
        }
        if not profile["field"] or not profile["audience"]:
            self.send_json(400, {"error": "Field and audience are required"})
            return

        try:
            post = generate_post(journey, platform, tone, post_type, profile)
        except Exception as error:
            self.log_error("post generation failed: %s", error)
            self.send_json(500, {"error": "Unable to generate post"})
            return
        self.send_json(200, {"post": post})

    def handle_transcribe(self) -> None:
        try:
            length = int(self.headers.get("Content-Length", "0"))
            if length > 5_000_000:
                self.send_json(413, {"error": "Audio is too large"})
                return
            audio = self.rfile.read(length)
        except ValueError:
            self.send_json(400, {"error": "Invalid audio request"})
            return
        if not audio:
            self.send_json(400, {"error": "Audio is required"})
            return
        content_type = self.headers.get("Content-Type", "")
        if "webm" in content_type:
            input_audio_codec = "webm"
        elif "mpeg" in content_type or "mp3" in content_type:
            input_audio_codec = "mp3"
        elif "wav" in content_type:
            input_audio_codec = "wav"
        elif "ogg" in content_type:
            input_audio_codec = "ogg"
        else:
            input_audio_codec = "webm"

        try:
            transcript = transcribe_audio(audio, input_audio_codec)
        except Exception as error:
            self.log_error("transcription failed: %s", error)
            self.send_json(500, {"error": "Unable to transcribe audio"})
            return
        self.send_json(200, {"transcript": transcript})

    def handle_translate(self) -> None:
        request = self.read_json()
        if request is None:
            return
        text = request.get("text", "").strip()
        target_language_code = request.get("target_language_code", "hi-IN")
        if not text:
            self.send_json(400, {"error": "Text is required"})
            return
        if target_language_code not in {
            "en-IN",
            "hi-IN",
            "bn-IN",
            "gu-IN",
            "kn-IN",
            "ml-IN",
            "mr-IN",
            "od-IN",
            "pa-IN",
            "ta-IN",
            "te-IN",
        }:
            self.send_json(400, {"error": "Invalid target language"})
            return

        try:
            translated = translate_text(text, target_language_code)
        except Exception as error:
            self.log_error("translation failed: %s", error)
            self.send_json(500, {"error": "Unable to translate text"})
            return
        self.send_json(200, {"translated_text": translated})

    def handle_speak(self) -> None:
        request = self.read_json()
        if request is None:
            return
        text = request.get("text", "").strip()
        language_code = request.get("language_code", "en-IN")
        if not text:
            self.send_json(400, {"error": "Text is required"})
            return
        if language_code not in {"en-IN", "hi-IN"}:
            self.send_json(400, {"error": "Invalid speech language"})
            return

        try:
            audio = speak_text(text, language_code)
        except Exception as error:
            self.log_error("speech generation failed: %s", error)
            self.send_json(500, {"error": "Unable to generate speech"})
            return
        self.send_json(200, {"audio": audio})

    def do_POST(self) -> None:
        path = urlparse(self.path).path
        if path == "/generate":
            self.handle_generate()
        elif path == "/transcribe":
            self.handle_transcribe()
        elif path == "/translate":
            self.handle_translate()
        elif path == "/speak":
            self.handle_speak()
        else:
            self.send_json(404, {"error": "Not found"})


if __name__ == "__main__":
    port = int(os.getenv("PORT", "8000"))
    print(f"Open http://127.0.0.1:{port}")
    ThreadingHTTPServer(("127.0.0.1", port), Handler).serve_forever()
