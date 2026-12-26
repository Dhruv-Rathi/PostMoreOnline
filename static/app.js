"use strict";

/* ---------- helpers ---------- */
const $ = (selector, root = document) => root.querySelector(selector);

function append(el, kids) {
  for (const kid of kids.flat(Infinity)) {
    if (kid == null || kid === false) continue;
    el.append(kid instanceof Node ? kid : document.createTextNode(String(kid)));
  }
}

/** Build DOM safely: all text goes through textContent, never innerHTML. */
function h(tag, props = {}, ...kids) {
  const el = document.createElement(tag);
  for (const [key, value] of Object.entries(props || {})) {
    if (value == null || value === false) continue;
    if (key === "class") el.className = value;
    else if (key === "for") el.htmlFor = value;
    else if (key.startsWith("on")) el.addEventListener(key.slice(2), value);
    else if (["value", "disabled", "href", "type", "placeholder", "rows", "maxLength", "selected", "checked", "hidden", "id", "name", "title", "target", "rel", "required"].includes(key)) el[key] = value;
    else el.setAttribute(key, value === true ? "" : value);
  }
  append(el, kids);
  return el;
}

const state = {
  config: null, me: null, radar: null, insights: null, concepts: null,
  ctx: null, draft: null, coach: null, progress: null,
};
const tzOffset = () => new Date().getTimezoneOffset();
const langName = (code) => (state.config.languages[code] || code);

async function api(path, { method = "GET", body, raw, type } = {}) {
  const options = { method, headers: {}, credentials: "same-origin" };
  if (raw) {
    options.body = raw;
    options.headers["Content-Type"] = type;
  } else if (body !== undefined) {
    options.body = JSON.stringify(body);
    options.headers["Content-Type"] = "application/json";
  }
  let response;
  try {
    response = await fetch(path, options);
  } catch {
    throw new Error("Cannot reach the server. Is it still running?");
  }
  let data = {};
  try { data = await response.json(); } catch { /* non-JSON error body */ }
  if (response.status === 401 && !path.startsWith("/api/login") && !path.startsWith("/api/signup")) {
    showAuth();
    throw new Error("Please log in");
  }
  if (!response.ok) throw new Error(data.error || "Something went wrong");
  return data;
}

let toastTimer;
function toast(message, bad = false) {
  const el = $("#toast");
  el.textContent = message;
  el.className = "toast" + (bad ? " bad" : "");
  el.hidden = false;
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => { el.hidden = true; }, bad ? 6000 : 3500);
}

async function busy(button, label, task) {
  const original = button.textContent;
  button.disabled = true;
  button.replaceChildren(h("span", { class: "spinner" }), label);
  try {
    return await task();
  } finally {
    button.disabled = false;
    button.textContent = original;
  }
}

function timeAgo(iso) {
  if (!iso) return "";
  const minutes = Math.max(0, Math.round((Date.now() - new Date(iso).getTime()) / 60000));
  if (minutes < 60) return `${Math.max(1, minutes)}m ago`;
  if (minutes < 60 * 24) return `${Math.round(minutes / 60)}h ago`;
  return `${Math.round(minutes / 1440)}d ago`;
}

function loadingCard(text) {
  return h("div", { class: "card empty" }, h("span", { class: "spinner" }), text);
}

function errorCard(message, retry) {
  return h("div", { class: "card empty" }, h("p", { class: "error" }, message), retry && h("button", { class: "btn", type: "button", onclick: retry }, "Try again"));
}

function needProfile() {
  return h("div", { class: "card empty" },
    h("h3", {}, "Tell us about your field first"),
    h("p", {}, "Your Radar, ideas and posts are built around your field, interests and audience."),
    h("a", { class: "btn primary", href: "#profile" }, "Set up your profile"));
}

/* ---------- auth ---------- */
let authMode = "login";

function showAuth() {
  $("#app").hidden = true;
  $("#auth-view").hidden = false;
}

function setAuthMode(mode) {
  authMode = mode;
  $("#tab-login").setAttribute("aria-selected", String(mode === "login"));
  $("#tab-signup").setAttribute("aria-selected", String(mode === "signup"));
  $("#auth-submit").textContent = mode === "login" ? "Log in" : "Create account";
  $("#auth-password").autocomplete = mode === "login" ? "current-password" : "new-password";
  $("#auth-error").textContent = "";
}

$("#tab-login").addEventListener("click", () => setAuthMode("login"));
$("#tab-signup").addEventListener("click", () => setAuthMode("signup"));
$("#auth-form").addEventListener("submit", async (event) => {
  event.preventDefault();
  const form = event.currentTarget;
  const error = $("#auth-error");
  error.textContent = "";
  if (!form.reportValidity()) return;
  try {
    await busy($("#auth-submit"), "One moment…", () => api(`/api/${authMode}`, {
      method: "POST",
      body: { username: form.username.value.trim(), password: form.password.value },
    }));
    form.password.value = "";
    await boot();
  } catch (err) {
    error.textContent = err.message;
  }
});

$("#logout").addEventListener("click", async () => {
  try { await api("/api/logout", { method: "POST", body: {} }); } catch { /* already logged out */ }
  Object.assign(state, { me: null, radar: null, insights: null, concepts: null, ctx: null, draft: null, coach: null, progress: null });
  for (const view of document.querySelectorAll("main section")) view.replaceChildren();
  createBuilt = false;
  showAuth();
});

/* ---------- shell ---------- */
function updateHeader() {
  const stats = state.me.stats;
  $("#pill-streak b").textContent = stats.streak;
  $("#pill-points b").textContent = stats.total_points;
}

async function refreshMe() {
  state.me = await api(`/api/me?tz=${tzOffset()}`);
  updateHeader();
}

const VIEWS = {
  radar: renderRadar, create: renderCreate, trend: renderTrend, progress: renderProgress, profile: renderProfile,
};

function route() {
  if (!state.me) return;
  let view = location.hash.slice(1);
  if (!VIEWS[view]) view = state.me.profile.field ? "radar" : "profile";
  for (const link of document.querySelectorAll("#nav a")) {
    if (link.dataset.view === view) link.setAttribute("aria-current", "page");
    else link.removeAttribute("aria-current");
  }
  for (const section of document.querySelectorAll("main section")) section.hidden = section.dataset.view !== view;
  window.scrollTo(0, 0);
  VIEWS[view]();
}
window.addEventListener("hashchange", route);

function go(view) {
  if (location.hash === `#${view}`) route();
  else location.hash = view;
}

async function boot() {
  try {
    if (!state.config) state.config = await api("/api/config");
    await refreshMe();
  } catch (err) {
    if (err.message !== "Please log in") $("#auth-error").textContent = err.message;
    return;
  }
  $("#auth-view").hidden = true;
  $("#app").hidden = false;
  route();
}

/* ---------- Radar ---------- */
function renderRadar(refresh = false) {
  const root = $("#view-radar");
  if (!state.me.profile.field) return root.replaceChildren(needProfile());
  if (state.radar && !refresh) return paintRadar();
  root.replaceChildren(loadingCard("Scanning Google News, Hacker News and dev.to, then ranking with Sarvam embeddings… (about 10 seconds)"));
  api(`/api/radar${refresh ? "?refresh=1" : ""}`)
    .then((data) => { state.radar = data; state.insights = null; paintRadar(); })
    .catch((err) => root.replaceChildren(errorCard(err.message, () => renderRadar(true))));
}

function paintRadar() {
  const root = $("#view-radar");
  const radar = state.radar;
  const refresh = h("button", { class: "btn", type: "button" }, "Refresh");
  refresh.addEventListener("click", () => { state.radar = null; renderRadar(true); });
  const insightsBox = h("div", { id: "insights-box" });
  root.replaceChildren(
    h("div", { class: "page-head" },
      h("div", {}, h("h2", {}, "Trend Radar"),
        h("p", { class: "muted" }, "What's moving right now in: ", radar.interests.map((t) => h("span", { class: "chip" }, t)))),
      refresh),
    insightsBox,
    radar.items.length
      ? h("div", { class: "grid" }, radar.items.map(trendCard))
      : h("div", { class: "card empty" }, "No fresh trends found for those interests. Try broader topics in your profile."),
    h("p", { class: "muted small-text" },
      `Ranked by ${radar.ranking === "embeddings" ? "Sarvam EmbeddingGemma similarity to your interests" : "keyword match (embeddings were unavailable)"}, engagement and freshness. ` +
      "Heat = overall score; Fit = relevance to you; multiple outlets covering a story boosts heat."),
  );
  if (radar.items.length) loadInsights(insightsBox);
}

function trendCard(item) {
  const outlets = item.covered_by || [item.source];
  const button = h("button", { class: "btn primary small", type: "button" }, "Make content");
  button.addEventListener("click", () => startCreate({
    idea: "", ctx: { source: "trend", ref: item.id, label: item.title },
  }));
  const engagement = item.engagement ? `${item.engagement} ${item.source === "dev.to" ? "reactions" : "points"}` : null;
  return h("article", { class: "card trend" },
    h("div", {},
      h("h3", {}, h("a", { href: item.url, target: "_blank", rel: "noopener noreferrer" }, item.title)),
      h("div", { class: "trend-meta" },
        outlets.map((name) => h("span", { class: "chip plain" }, name)),
        outlets.length > 1 && h("span", {}, `covered by ${outlets.length} sources`),
        engagement && h("span", {}, engagement),
        item.comments ? h("span", {}, `${item.comments} comments`) : null,
        item.published && h("span", {}, timeAgo(item.published)),
        h("span", {}, `Fit ${item.fit}%`))),
    h("div", { class: "heat" },
      h("div", { class: "heat-label" }, h("span", {}, "Heat"), h("b", {}, item.heat)),
      meter(item.heat), button));
}

function meter(percent, good = false) {
  const fill = h("i");
  fill.style.width = `${Math.max(0, Math.min(100, percent))}%`;
  return h("div", { class: "meter" + (good ? " good" : ""), role: "meter", "aria-valuenow": percent, "aria-valuemin": 0, "aria-valuemax": 100 }, fill);
}

async function loadInsights(box) {
  box.replaceChildren(loadingCard("Sarvam 105B is reading these headlines for you…"));
  try {
    state.insights = state.insights || await api("/api/insights", { method: "POST", body: {} });
  } catch (err) {
    box.replaceChildren(errorCard(err.message, () => loadInsights(box)));
    return;
  }
  const data = state.insights;
  box.replaceChildren(
    h("div", { class: "card insight" },
      h("h3", {}, "What this means for you"),
      h("p", {}, data.summary),
      h("div", { class: "grid three themes" }, data.themes.map(themeCard)),
      data.whitespace.length > 0 && h("div", {},
        h("h3", {}, "Gaps you could own"),
        h("ul", { class: "whitespace" }, data.whitespace.map((w) => h("li", {}, w))))));
}

function themeCard(theme) {
  const first = theme.items.map((n) => state.radar.items[n - 1]).find(Boolean);
  const button = h("button", { class: "btn small", type: "button" }, "Write from this angle");
  button.addEventListener("click", () => startCreate({
    idea: `${theme.your_angle}\n\n[Add your own real experience or opinion here so the post sounds like you.]`,
    ctx: first ? { source: "trend", ref: first.id, label: first.title } : { source: "manual", ref: "", label: theme.name },
  }));
  return h("div", { class: "card theme" },
    h("h3", {}, theme.name),
    h("p", { class: "muted" }, theme.why_trending),
    h("p", {}, h("b", {}, "Your angle: "), theme.your_angle),
    theme.hook && h("p", { class: "hook" }, `“${theme.hook}”`),
    button);
}

/* ---------- Create ---------- */
let createBuilt = false;
const cr = {};

function option(value, label, selected) {
  return h("option", { value, selected }, label);
}

function renderCreate() {
  const root = $("#view-create");
  if (!state.me.profile.field) return root.replaceChildren(needProfile());
  if (!createBuilt) buildCreate(root);
  loadDrafts();
}

function buildCreate(root) {
  const { languages, platforms, post_types: types, tones } = state.config;
  cr.idea = h("textarea", { id: "idea", maxLength: 3000, placeholder: "Share what happened, what you learned, or what you think. Real details make the best posts: what you did, what surprised you, what you'd tell a friend." });
  cr.mode = h("select", { "aria-label": "Dictation mode" },
    option("transcribe", "Transcribe as spoken"), option("translate", "Speak any language → English text"), option("codemix", "Code-mixed (Hinglish etc.)"));
  cr.dictate = h("button", { class: "btn", type: "button" }, "🎙 Dictate");
  cr.dictateStatus = h("span", { class: "muted small-text", "aria-live": "polite" });
  cr.type = h("select", { id: "post-type" }, types.map((t) => option(t, t)));
  cr.platform = h("select", { id: "platform" }, platforms.map((p) => option(p, p)));
  cr.tone = h("select", { id: "tone" }, tones.map((t) => option(t, t)));
  cr.language = h("select", { id: "language" }, Object.entries(languages).map(([code, name]) => option(code, name, code === state.me.profile.language)));
  cr.context = h("div");
  cr.generate = h("button", { class: "btn primary wide", type: "submit" }, "Generate post");
  cr.error = h("p", { class: "error", role: "alert" });
  cr.draftBox = h("div");
  cr.recent = h("div");

  const form = h("form", { class: "card", novalidate: true, onsubmit: onGenerate },
    cr.context,
    h("label", { for: "idea" }, "What do you want to share?"),
    cr.idea,
    h("div", { class: "btn-row" }, cr.dictate, cr.mode, cr.dictateStatus),
    h("div", { class: "grid two" },
      h("div", {}, h("label", { for: "post-type" }, "Post type"), cr.type),
      h("div", {}, h("label", { for: "platform" }, "Platform"), cr.platform),
      h("div", {}, h("label", { for: "tone" }, "Tone"), cr.tone),
      h("div", {}, h("label", { for: "language" }, "Write in"), cr.language)),
    cr.error, cr.generate);
  cr.dictate.addEventListener("click", toggleDictation);
  root.replaceChildren(
    h("div", { class: "page-head" }, h("div", {}, h("h2", {}, "Create"), h("p", { class: "muted" }, "Turn an idea into a post in your voice, then check it, translate it and publish."))),
    h("div", { class: "grid two" }, form, cr.draftBox),
    h("div", { class: "card" }, h("h3", {}, "Recent drafts"), cr.recent));
  createBuilt = true;
  paintDraft();
}

function startCreate({ idea, ctx }) {
  go("create");
  if (!createBuilt) renderCreate();
  state.ctx = ctx || null;
  cr.idea.value = idea || "";
  paintContext();
  cr.idea.focus();
}

function paintContext() {
  const ctx = state.ctx;
  if (!ctx) return cr.context.replaceChildren();
  const clear = h("button", { class: "btn ghost small", type: "button" }, "Remove");
  clear.addEventListener("click", () => { state.ctx = null; paintContext(); });
  const kind = ctx.source === "trend" ? "Riding a trend" : ctx.source === "starter" ? "Starting your own trend" : "Angle";
  cr.context.replaceChildren(h("div", { class: "context" },
    h("span", {}, h("b", {}, kind + ": "), ctx.label,
      ctx.source !== "manual" && h("span", { class: "muted small-text" }, "  · earns bonus points")),
    clear));
}

let recorder = null;
let chunks = [];

async function toggleDictation() {
  if (recorder && recorder.state === "recording") return recorder.stop();
  if (!navigator.mediaDevices || !window.MediaRecorder) {
    cr.dictateStatus.textContent = "This browser can't record audio.";
    return;
  }
  try {
    const stream = await navigator.mediaDevices.getUserMedia({ audio: true });
    recorder = new MediaRecorder(stream);
    chunks = [];
    recorder.addEventListener("dataavailable", (e) => { if (e.data.size) chunks.push(e.data); });
    recorder.addEventListener("stop", async () => {
      stream.getTracks().forEach((track) => track.stop());
      cr.dictate.disabled = true;
      cr.dictate.textContent = "Transcribing…";
      cr.dictateStatus.textContent = "";
      try {
        const blob = new Blob(chunks, { type: recorder.mimeType || "audio/webm" });
        const data = await api(`/api/transcribe?mode=${cr.mode.value}`, { method: "POST", raw: blob, type: blob.type });
        cr.idea.value = cr.idea.value ? `${cr.idea.value.trim()}\n${data.transcript}` : data.transcript;
        cr.dictateStatus.textContent = "Added to your idea. Edit anything that's off.";
      } catch (err) {
        cr.dictateStatus.textContent = err.message;
      } finally {
        cr.dictate.disabled = false;
        cr.dictate.textContent = "🎙 Dictate";
      }
    });
    recorder.start();
    cr.dictate.textContent = "⏹ Stop recording";
    cr.dictateStatus.textContent = "Listening… speak in any Indian language or English.";
  } catch (err) {
    cr.dictateStatus.textContent = err.name === "NotAllowedError" ? "Microphone permission was denied." : err.message;
  }
}

async function onGenerate(event) {
  event.preventDefault();
  cr.error.textContent = "";
  if (!cr.idea.value.trim()) { cr.error.textContent = "Add an idea first (or dictate one)."; return; }
  const ctx = state.ctx;
  try {
    const draft = await busy(cr.generate, "Writing…", () => api("/api/generate", {
      method: "POST",
      body: {
        idea: cr.idea.value, post_type: cr.type.value, platform: cr.platform.value, tone: cr.tone.value,
        language: cr.language.value, source: ctx ? ctx.source : "manual", source_ref: ctx ? ctx.ref : "",
      },
    }));
    state.draft = draft;
    state.coach = null;
    if (ctx && ctx.source !== "manual" && draft.source === "manual") toast("Trend bonus not applied: that trend is no longer in your feed.");
    paintDraft();
    cr.draftBox.scrollIntoView({ behavior: "smooth", block: "nearest" });
  } catch (err) {
    cr.error.textContent = err.message;
  }
}

function charLimit(platform) { return platform === "X" ? 280 : platform === "LinkedIn" ? 3000 : platform === "Instagram" ? 2200 : null; }

function paintDraft() {
  const draft = state.draft;
  if (!draft) {
    cr.draftBox.replaceChildren(h("div", { class: "card empty" }, h("h3", {}, "Your draft appears here"), h("p", {}, "Generate a post, edit it, then score it, translate it, listen to it, and log it for points.")));
    return;
  }
  const editor = h("textarea", { class: "draft-text", id: "draft-text", "aria-label": "Draft text", value: draft.content });
  const counter = h("span");
  const updateCounter = () => {
    const limit = charLimit(draft.platform);
    const length = editor.value.length;
    counter.className = limit && length > limit && draft.platform === "X" ? "over" : "";
    counter.textContent = limit ? `${length} / ${limit}` : `${length} characters`;
  };
  editor.addEventListener("input", () => {
    draft.content = editor.value;
    updateCounter();
    if (state.coach) coachBox.classList.add("stale");
  });
  updateCounter();

  const status = h("p", { class: "muted small-text", "aria-live": "polite" });
  const audio = h("audio", { controls: true, hidden: true });
  const coachBox = h("div", { class: "coach", hidden: true });
  const logBox = h("div", { hidden: true });

  const copy = h("button", { class: "btn small", type: "button" }, "Copy");
  copy.addEventListener("click", async () => {
    try { await navigator.clipboard.writeText(editor.value); toast("Copied to clipboard"); } catch { toast("Couldn't copy; select the text manually", true); }
  });

  const listen = h("button", { class: "btn small", type: "button" }, "🔊 Listen");
  listen.addEventListener("click", () => busy(listen, "Speaking…", async () => {
    try {
      const data = await api("/api/speak", { method: "POST", body: { text: editor.value.slice(0, 2500), language: draft.language } });
      audio.src = `data:audio/mp3;base64,${data.audio}`;
      audio.hidden = false;
      await audio.play().catch(() => {});
    } catch (err) { status.textContent = err.message; }
  }));

  const targetSelect = h("select", { "aria-label": "Translate to" },
    Object.entries(state.config.languages).map(([code, name]) => option(code, name, code === (draft.language === "hi-IN" ? "en-IN" : "hi-IN"))));
  const translate = h("button", { class: "btn small", type: "button" }, "Translate");
  translate.addEventListener("click", () => busy(translate, "Translating…", async () => {
    try {
      const data = await api("/api/translate", { method: "POST", body: { text: editor.value, target: targetSelect.value, draft_id: draft.draft_id } });
      editor.value = data.translated;
      draft.content = data.translated;
      draft.language = data.language;
      status.textContent = `Translated ${langName(data.source_language)} → ${langName(data.language)} with Sarvam Translate (source detected by language ID).`;
      langBadge.textContent = langName(draft.language);
      updateCounter();
    } catch (err) { status.textContent = err.message; }
  }));

  const coach = h("button", { class: "btn small primary", type: "button" }, "Score my post");
  coach.addEventListener("click", () => runCoach(coach, editor, coachBox, status));

  const post = h("button", { class: "btn small", type: "button" }, draft.logged ? "Logged ✓" : "I posted this");
  post.disabled = !!draft.logged;
  post.addEventListener("click", () => { logBox.hidden = !logBox.hidden; if (!logBox.hidden) paintLog(logBox, draft, post); });

  const langBadge = h("span", { class: "chip plain" }, langName(draft.language));
  cr.draftBox.replaceChildren(h("div", { class: "card" },
    h("div", { class: "draft-meta" }, h("span", {}, h("b", {}, draft.platform), " ", langBadge, draft.source !== "manual" && h("span", { class: "chip" }, draft.source === "trend" ? "Trend ride" : "Trendsetter"),
      draft.fact_check === "verified" && h("span", { class: "chip good", title: "Sarvam Prism found no claims beyond what you told us" }, "✓ Facts match your input"),
      draft.fact_check === "flagged" && h("span", { class: "chip warn", title: "Sarvam Prism thinks this may include details you did not provide" }, "⚠ Check the facts")), counter),
    draft.fact_check === "flagged" && h("p", { class: "warn-box", role: "alert" }, "This draft may include personal details you didn't give us. Remove or correct anything that isn't true before you post it."),
    editor,
    h("div", { class: "btn-row" }, coach, copy, listen, targetSelect, translate, post),
    status, audio, coachBox, logBox));
  if (state.coach) paintCoach(coachBox, editor, status);
}

async function runCoach(button, editor, box, status) {
  if (!editor.value.trim()) return;
  await busy(button, "Scoring…", async () => {
    try {
      state.coach = await api("/api/coach", { method: "POST", body: { content: editor.value, draft_id: state.draft.draft_id } });
      state.draft.content = editor.value;
      paintCoach(box, editor, status);
    } catch (err) { status.textContent = err.message; }
  });
}

function paintCoach(box, editor, status) {
  const coach = state.coach;
  const failing = coach.checks.filter((c) => !c.pass);
  const improve = h("button", { class: "btn small primary", type: "button" }, "Make it stronger");
  improve.addEventListener("click", () => busy(improve, "Rewriting…", async () => {
    try {
      const data = await api("/api/improve", { method: "POST", body: {
        content: editor.value, platform: state.draft.platform, failing: failing.map((c) => c.id), draft_id: state.draft.draft_id,
      } });
      editor.value = data.content;
      state.draft.content = data.content;
      state.coach = null;
      box.hidden = true;
      status.textContent = "Rewritten. Score it again to check the improvement (and earn the quality bonus at 4.0+).";
      editor.dispatchEvent(new Event("input"));
    } catch (err) { status.textContent = err.message; }
  }));
  box.classList.remove("stale");
  box.hidden = false;
  append(box, []);
  box.replaceChildren();
  append(box, [
    h("div", { class: "btn-row" },
      h("div", { class: "score" }, coach.quality.toFixed(1), h("small", {}, " / 5")),
      h("div", {}, h("b", {}, coach.quality >= 4 ? "Strong post" : coach.quality >= 3 ? "Solid, with room to grow" : "Needs work"),
        h("div", { class: "muted small-text" }, coach.quality >= 4 ? "Earns a +5 quality bonus when you log it." : "Reach 4.0 for a +5 quality bonus."))),
    h("ul", { class: "checks" }, coach.checks.map((check) => h("li", {},
      h("span", { class: "mark " + (check.pass ? "pass" : "fail"), "aria-label": check.pass ? "Pass" : "Needs work" }, check.pass ? "✓" : "✗"),
      h("span", {}, check.label),
      meter(Math.round(check.probability * 100), check.pass),
      !check.pass && h("span", { class: "tip" }, check.tip)))),
    failing.length > 0 ? improve : null,
    h("p", { class: "muted small-text" }, "Scored by Sarvam Prism (Decisions API); each check is a calibrated probability. Edit the text, then score again."),
  ]);
}

function paintLog(box, draft, postButton) {
  const platform = h("select", { id: "log-platform" }, state.config.platforms.map((p) => option(p, p, p === draft.platform)));
  const url = h("input", { id: "log-url", type: "url", placeholder: "https://… (optional, but each link counts once)", maxLength: 500 });
  const submit = h("button", { class: "btn primary", type: "button" }, "Log post & earn points");
  const error = h("p", { class: "error", role: "alert" });
  submit.addEventListener("click", async () => {
    error.textContent = "";
    try {
      const result = await busy(submit, "Logging…", () => api("/api/log-post", { method: "POST", body: {
        draft_id: draft.draft_id, platform: platform.value, url: url.value.trim(), tz_offset: tzOffset(),
      } }));
      draft.logged = 1;
      postButton.textContent = "Logged ✓";
      postButton.disabled = true;
      box.hidden = true;
      await refreshMe();
      showReward(result);
    } catch (err) { error.textContent = err.message; }
  });
  box.replaceChildren(h("div", { class: "log-panel" },
    h("b", {}, "Posted it? Tell us where."),
    h("p", { class: "muted small-text" }, "Points are self-reported, so we cap scoring at 2 posts per day and count each draft and link once."),
    h("label", { for: "log-platform" }, "Platform"), platform,
    h("label", { for: "log-url" }, "Link to the post"), url, error, h("div", { class: "btn-row" }, submit)));
}

async function loadDrafts() {
  try {
    const { drafts } = await api("/api/drafts");
    cr.recent.replaceChildren(drafts.length
      ? h("ul", { class: "recent-drafts" }, drafts.map((d) => {
        const item = h("button", { type: "button" },
          h("b", {}, d.platform), " · ", langName(d.language), " · ", timeAgo(d.created_at.replace(" ", "T") + "Z"),
          d.logged ? " · logged ✓" : "", d.quality != null ? ` · scored ${d.quality}` : "",
          h("span", { class: "snippet" }, d.content));
        item.addEventListener("click", () => {
          state.draft = { draft_id: d.id, content: d.content, language: d.language, platform: d.platform, source: "manual", logged: d.logged };
          state.coach = null;
          paintDraft();
          cr.draftBox.scrollIntoView({ behavior: "smooth", block: "nearest" });
        });
        return h("li", {}, item);
      }))
      : h("p", { class: "muted" }, "Nothing yet. Your generated posts will be saved here."));
  } catch { /* drafts list is optional */ }
}

/* ---------- Start a trend ---------- */
function renderTrend() {
  const root = $("#view-trend");
  if (!state.me.profile.field) return root.replaceChildren(needProfile());
  const find = h("button", { class: "btn primary", type: "button" }, state.concepts ? "Get new ideas" : "Find my trend ideas");
  const results = h("div", { class: "grid" });
  find.addEventListener("click", () => busy(find, "Sarvam is brainstorming…", async () => {
    try {
      state.concepts = (await api("/api/start-trend", { method: "POST", body: {} })).concepts;
      paintConcepts(results);
    } catch (err) { results.replaceChildren(errorCard(err.message)); }
  }));
  root.replaceChildren(
    h("div", { class: "page-head" }, h("div", {}, h("h2", {}, "Start a trend"),
      h("p", { class: "muted" }, "Following trends gets you seen. Starting one makes you known. These concepts fill gaps in what's being said in your field right now.")), find),
    results);
  if (state.concepts) paintConcepts(results);
  else results.replaceChildren(h("div", { class: "card empty" }, "Click “Find my trend ideas” and Sarvam will study your Radar for gaps, then propose original formats with a 7-day series."));
}

function paintConcepts(box) {
  box.replaceChildren(...state.concepts.map(conceptCard));
}

function conceptCard(concept) {
  const useHook = h("button", { class: "btn small primary", type: "button" }, "Write the launch post");
  useHook.addEventListener("click", () => startCreate({
    idea: `Launching a new series: ${concept.name} ${concept.hashtag}\n${concept.pitch}\nFormat: ${concept.format}\nOpening line: ${concept.hook}\n\n[Add why this matters to you, in your own words.]`,
    ctx: { source: "starter", ref: concept.name, label: `${concept.name} (launch)` },
  }));
  const row = (label, value) => value ? [h("dt", {}, label), h("dd", {}, value)] : [];
  return h("article", { class: "card concept" },
    h("h3", {}, concept.name, " ", h("span", { class: "hashtag" }, concept.hashtag)),
    h("p", {}, concept.pitch),
    h("dl", {}, row("Format", concept.format), row("Hook", `“${concept.hook}”`), row("Why it can catch on", concept.why_it_can_catch_on), row("The gap it fills", concept.gap)),
    h("div", { class: "btn-row" }, useHook),
    concept.series.length > 0 && h("div", {}, h("h3", {}, "7-day series"),
      h("ol", { class: "series" }, concept.series.map((text, index) => {
        const write = h("button", { class: "btn small", type: "button" }, "Write");
        write.addEventListener("click", () => startCreate({
          idea: `${concept.name} ${concept.hashtag}, day ${index + 1}: ${text}\n\n[Add your own real example or experience.]`,
          ctx: { source: "starter", ref: concept.name, label: `${concept.name}, day ${index + 1}` },
        }));
        return h("li", {}, h("span", { class: "day" }, `Day ${index + 1}`), h("span", {}, text), write);
      }))));
}

/* ---------- Progress ---------- */
const BADGE_ICONS = { first_post: "🌱", ten_posts: "🔟", streak_3: "🔥", streak_7: "🏆", weekly_warrior: "⚔️", trend_rider: "🏄", trendsetter: "🚀", polyglot: "🗣️", quality_writer: "✍️" };

async function renderProgress() {
  const root = $("#view-progress");
  root.replaceChildren(loadingCard("Loading your progress…"));
  try {
    const [progress, board] = await Promise.all([api(`/api/progress?tz=${tzOffset()}`), api("/api/leaderboard?period=week")]);
    state.progress = progress;
    paintProgress(root, progress, board);
    refreshMe();
  } catch (err) { root.replaceChildren(errorCard(err.message, renderProgress)); }
}

function paintProgress(root, p, board) {
  const level = p.level;
  const boardBox = h("div");
  const paintBoard = (data) => boardBox.replaceChildren(data.rows.length
    ? h("table", {}, h("thead", {}, h("tr", {}, h("th", {}, "#"), h("th", {}, "Creator"), h("th", { class: "num" }, "Posts"), h("th", { class: "num" }, "Points"))),
      h("tbody", {}, data.rows.map((r) => h("tr", { class: r.you ? "you" : "" }, h("td", {}, r.rank), h("td", {}, r.username + (r.you ? " (you)" : "")), h("td", { class: "num" }, r.posts), h("td", { class: "num" }, r.points)))))
    : h("p", { class: "muted" }, "No one has scored yet. Be the first."));
  paintBoard(board);
  const period = h("select", { "aria-label": "Leaderboard period" }, option("week", "This week"), option("all", "All time"));
  period.addEventListener("change", async () => { try { paintBoard(await api(`/api/leaderboard?period=${period.value}`)); } catch (e) { toast(e.message, true); } });

  const first = new Date(p.calendar[0].date + "T00:00:00");
  const pad = (first.getDay() + 6) % 7; // Monday-first grid
  const cells = [...Array(pad)].map(() => h("i", { class: "pad" }),)
    .concat(p.calendar.map((d) => h("i", { class: d.count >= 2 ? "l2" : d.count ? "l1" : "", title: `${d.date}: ${d.count} post${d.count === 1 ? "" : "s"}` })));
  const dayNames = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"];

  const manualPlatform = h("select", { id: "m-platform", "aria-label": "Platform" }, state.config.platforms.map((x) => option(x, x)));
  const manualUrl = h("input", { id: "m-url", type: "url", placeholder: "Link to your post (optional)", "aria-label": "Post link", maxLength: 500 });
  const manualGo = h("button", { class: "btn primary", type: "button" }, "Log it");
  const manualError = h("p", { class: "error", role: "alert" });
  manualGo.addEventListener("click", async () => {
    manualError.textContent = "";
    try {
      const result = await busy(manualGo, "Logging…", () => api("/api/log-post", { method: "POST", body: { platform: manualPlatform.value, url: manualUrl.value.trim(), tz_offset: tzOffset() } }));
      showReward(result);
      renderProgress();
    } catch (err) { manualError.textContent = err.message; }
  });

  root.replaceChildren(
    h("div", { class: "page-head" }, h("div", {}, h("h2", {}, "Your progress"), h("p", { class: "muted" }, p.posted_today ? "You've posted today. Streak safe. 🔥" : p.streak > 0 ? "Post today to keep your streak alive." : "Post today to start a streak."))),
    h("div", { class: "stats" },
      h("div", { class: "card stat" }, h("div", { class: "lbl" }, "Points"), h("div", { class: "num" }, p.total_points),
        h("p", { class: "muted small-text" }, level.next ? `${level.name} → ${level.next} at ${level.ceiling}` : `${level.name}: top level`), meter(Math.round(level.progress * 100), true)),
      h("div", { class: "card stat" }, h("div", { class: "lbl" }, "Current streak"), h("div", { class: "num" }, `🔥 ${p.streak}`), h("p", { class: "muted small-text" }, `Best: ${p.best_streak} day${p.best_streak === 1 ? "" : "s"}`)),
      h("div", { class: "card stat" }, h("div", { class: "lbl" }, "This week"), h("div", { class: "num" }, `${p.week_days} / 7`), h("p", { class: "muted small-text" }, p.week_days >= 5 ? "Weekly Warrior pace!" : p.week_days >= 3 ? "3-day bonus earned. 5 days is next." : "3 days earns a +20 bonus.")),
      h("div", { class: "card stat" }, h("div", { class: "lbl" }, "Posts logged"), h("div", { class: "num" }, p.posts), h("p", { class: "muted small-text" }, level.name))),
    h("div", { class: "grid two", },
      h("div", { class: "card" }, h("h3", {}, "This week"),
        h("div", { class: "week" }, p.week.map((d, i) => h("div", { class: "day-chip" + (d.posted ? " posted" : "") + (d.date === p.today ? " today" : "") }, dayNames[i], h("b", {}, d.posted ? "✓" : "·")))),
        h("h3", { class: "section-gap" }, "Last 5 weeks"), h("div", { class: "heatmap", role: "img", "aria-label": "Posting calendar" }, cells)),
      h("div", { class: "card" }, h("h3", {}, "Posted something elsewhere?"), h("p", { class: "muted small-text" }, "Log posts you published without using the editor to keep your streak going."),
        h("label", { for: "m-platform" }, "Platform"), manualPlatform, h("label", { for: "m-url" }, "Link"), manualUrl, manualError, h("div", { class: "btn-row" }, manualGo))),
    h("div", { class: "card" }, h("h3", {}, "Badges"), h("div", { class: "badges" }, p.badges.map((b) =>
      h("div", { class: "badge" + (b.earned ? " earned" : ""), title: b.detail }, h("div", { class: "ico", "aria-hidden": "true" }, BADGE_ICONS[b.code] || "⭐"), h("b", {}, b.label), h("span", {}, b.earned ? "Earned" : b.detail))))),
    h("div", { class: "grid two" },
      h("div", { class: "card" }, h("div", { class: "page-head" }, h("h3", {}, "Leaderboard"), period), boardBox),
      h("div", { class: "card" }, h("h3", {}, "How points work"),
        h("table", {}, h("tbody", {}, p.rules.map((r) => h("tr", {}, h("td", {}, h("b", {}, r.label), h("div", { class: "muted small-text" }, r.detail)), h("td", { class: "num" }, h("b", {}, r.points))))))),),
    h("div", { class: "card" }, h("h3", {}, "Recent posts"),
      p.recent.length ? h("ul", { class: "recent" }, p.recent.map((r) => h("li", {},
        h("span", {}, h("b", {}, r.platform), ` · ${r.date}`, r.breakdown.length > 1 ? ` · ${r.breakdown.slice(1).map((b) => b.label).join(", ")}` : "", r.url ? h("a", { href: r.url, target: "_blank", rel: "noopener noreferrer" }, "  link ↗") : null),
        h("span", { class: "pts" }, r.counted ? `+${r.points}` : "0 (daily cap)")))) : h("p", { class: "muted" }, "No posts logged yet.")));
}

function showReward(result) {
  const root = $("#modal-root");
  const close = () => { root.replaceChildren(); };
  const done = h("button", { class: "btn primary wide", type: "button", onclick: close }, "Keep going");
  const modal = h("div", { class: "modal", role: "dialog", "aria-modal": "true", "aria-label": "Points earned" },
    h("div", {}, result.counted ? "Post logged!" : "Logged, but no points"),
    h("div", { class: "big" }, result.counted ? `+${result.points}` : "0"),
    h("ul", {}, result.items.map((i) => h("li", {}, h("span", {}, i.label), h("b", {}, i.points ? `+${i.points}` : "–")))),
    result.new_badges.length > 0 && h("p", {}, "🎖️ New badge: ", h("b", {}, result.new_badges.map((b) => b.label).join(", "))),
    h("p", { class: "muted" }, `Streak ${result.streak} 🔥 · Total ${result.total_points} ⭐ · ${result.level.name}`),
    done);
  const backdrop = h("div", { class: "modal-bg", onclick: (e) => { if (e.target === backdrop) close(); } }, modal);
  backdrop.addEventListener("keydown", (e) => { if (e.key === "Escape") close(); });
  root.replaceChildren(backdrop);
  done.focus();
}

/* ---------- Profile ---------- */
function renderProfile() {
  const root = $("#view-profile");
  const p = state.me.profile;
  const { voices, languages } = state.config;
  const field = (id, label, value, hint, extra = {}) => h("div", {},
    h("label", { for: id }, label), h("input", { id, name: id, value, maxLength: extra.max || 200, required: !!extra.required, placeholder: hint }));
  const voice = h("select", { id: "voice", name: "voice" }, voices.map((v) => option(v, v, v === p.voice)));
  const language = h("select", { id: "language-pref", name: "language" }, Object.entries(languages).map(([c, n]) => option(c, n, c === p.language)));
  const error = h("p", { class: "error", role: "alert" });
  const save = h("button", { class: "btn primary", type: "submit" }, "Save profile");
  const form = h("form", { class: "card", novalidate: true },
    h("div", { class: "grid two" },
      field("name", "Your name", p.name, "How you'd sign your posts", { max: 60 }),
      field("field", "Your field *", p.field, "e.g. fitness, product design, personal finance, cybersecurity", { max: 80, required: true }),
      field("interests", "Other topics you care about", p.interests, "comma-separated, e.g. running, healthy cooking (up to 4 topics power your Radar)"),
      field("expertise", "Your expertise", p.expertise, "e.g. certified coach, 5 years in UX, self-taught developer"),
      field("audience", "Who do you want to reach?", p.audience, "e.g. busy professionals, first-time founders", { max: 120 }),
      field("goal", "Your brand goal", p.goal, "e.g. become a trusted voice on sustainable fitness")),
    h("div", { class: "grid two" },
      h("div", {}, h("label", { for: "voice" }, "Your voice"), voice),
      h("div", {}, h("label", { for: "language-pref" }, "Default posting language"), language)),
    error, h("div", { class: "btn-row" }, save));
  form.addEventListener("submit", async (event) => {
    event.preventDefault();
    error.textContent = "";
    if (!form.field.value.trim()) { error.textContent = "Your field is required."; form.field.focus(); return; }
    const body = Object.fromEntries(new FormData(form).entries());
    try {
      const radarChanged = body.field !== p.field || body.interests !== p.interests;
      await busy(save, "Saving…", () => api("/api/profile", { method: "POST", body }));
      if (radarChanged) { state.radar = null; state.insights = null; state.concepts = null; }
      await refreshMe();
      createBuilt = false;
      toast("Profile saved");
      go("radar");
    } catch (err) { error.textContent = err.message; }
  });
  root.replaceChildren(
    h("div", { class: "page-head" }, h("div", {}, h("h2", {}, "Your brand profile"),
      h("p", { class: "muted" }, "Everything the Radar and your posts are built around. Only the facts you put here are used; nothing gets invented."))),
    form);
}

setAuthMode("login");
boot();
