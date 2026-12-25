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


def generate_post(journey: str, platform: str, tone: str) -> str:
    load_env()
    api_key = os.getenv("SARVAM_API_KEY")
    if not api_key:
        raise RuntimeError("SARVAM_API_KEY is missing from .env")

    client = SarvamAI(api_subscription_key=api_key)
    response = client.chat.completions(
        model="sarvam-105b",
        messages=[
            {
                "role": "system",
                "content": (
                    "You write engaging social posts for developers. "
                    "Use only facts supplied by the user. Keep the post concise, "
                    "specific, and easy to read."
                ),
            },
            {
                "role": "user",
                "content": (
                    f"Create a {tone.lower()} post for {platform}. "
                    "Use a strong opening, explain the problem and build, "
                    "highlight the most interesting decision or result, and "
                    "end with a short call to action. Add relevant hashtags. "
                    "Do not invent facts.\n\n"
                    f"Developer's journey:\n{journey}"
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


PAGE = """<!doctype html>
<html lang="en">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>Post More Online</title>
  <style>
    :root { font-family: system-ui, sans-serif; color: #17211b; background: #f4f7f5; }
    body { margin: 0; }
    main { max-width: 760px; margin: 48px auto; padding: 0 20px; }
    h1 { margin-bottom: 8px; }
    .subtitle { color: #526159; margin-top: 0; }
    form, .result { background: white; padding: 24px; border-radius: 16px; box-shadow: 0 8px 30px #17331f14; }
    label { display: block; font-weight: 700; margin-top: 18px; }
    textarea, select, button { width: 100%; box-sizing: border-box; font: inherit; }
    textarea { min-height: 180px; padding: 12px; margin-top: 8px; border: 1px solid #b7c4bc; border-radius: 8px; }
    select { padding: 10px; margin-top: 8px; border: 1px solid #b7c4bc; border-radius: 8px; }
    button { margin-top: 20px; padding: 12px; border: 0; border-radius: 8px; background: #197a50; color: white; font-weight: 700; cursor: pointer; }
    button:disabled { opacity: .65; cursor: wait; }
    .result { margin-top: 24px; display: none; white-space: pre-wrap; line-height: 1.55; }
    .result button { width: auto; padding: 8px 14px; margin-top: 16px; }
    .error { color: #b42318; }
  </style>
</head>
<body>
  <main>
    <h1>Post More Online</h1>
    <p class="subtitle">Turn your hackathon build journey into an engaging social post.</p>
    <form id="post-form">
      <label for="journey">Your build journey</label>
      <textarea id="journey" name="journey" required placeholder="What did you build? What problem did it solve? What was the most interesting decision or result?"></textarea>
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
      <button type="submit">Generate post</button>
    </form>
    <section id="result" class="result" aria-live="polite"></section>
  </main>
  <script>
    const form = document.querySelector("#post-form");
    const result = document.querySelector("#result");
    form.addEventListener("submit", async (event) => {
      event.preventDefault();
      const button = form.querySelector("button");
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
            journey: form.elements.journey.value,
            platform: form.elements.platform.value,
            tone: form.elements.tone.value
          })
        });
        const data = await response.json();
        if (!response.ok) throw new Error(data.error || "Generation failed");
        result.textContent = data.post;
        const copyButton = document.createElement("button");
        copyButton.textContent = "Copy post";
        copyButton.addEventListener("click", () => navigator.clipboard.writeText(data.post));
        result.appendChild(copyButton);
      } catch (error) {
        result.className = "result error";
        result.textContent = error.message;
      } finally {
        button.disabled = false;
        button.textContent = "Generate post";
      }
    });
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

    def do_POST(self) -> None:
        if urlparse(self.path).path != "/generate":
            self.send_json(404, {"error": "Not found"})
            return

        try:
            length = int(self.headers.get("Content-Length", "0"))
            if length > 20_000:
                self.send_json(413, {"error": "Journey is too long"})
                return
            request = json.loads(self.rfile.read(length))
        except (json.JSONDecodeError, ValueError):
            self.send_json(400, {"error": "Invalid JSON"})
            return
        if not isinstance(request, dict):
            self.send_json(400, {"error": "Invalid JSON"})
            return

        journey = request.get("journey", "").strip()
        platform = request.get("platform", "General")
        tone = request.get("tone", "Engaging")
        if not journey:
            self.send_json(400, {"error": "Journey is required"})
            return
        if platform not in {"LinkedIn", "X", "General"}:
            self.send_json(400, {"error": "Invalid platform"})
            return
        if tone not in {"Engaging", "Professional", "Casual"}:
            self.send_json(400, {"error": "Invalid tone"})
            return

        try:
            post = generate_post(journey, platform, tone)
        except Exception as error:
            self.log_error("post generation failed: %s", error)
            self.send_json(500, {"error": "Unable to generate post"})
            return
        self.send_json(200, {"post": post})


if __name__ == "__main__":
    port = int(os.getenv("PORT", "8000"))
    print(f"Open http://127.0.0.1:{port}")
    ThreadingHTTPServer(("127.0.0.1", port), Handler).serve_forever()
