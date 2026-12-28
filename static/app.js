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

const SAMPLE_PROFILE = {
  name: "Sam",
  field: "software engineering",
  interests: "AI agents, developer tools",
  expertise: "Builds practical tools for developers",
  audience: "developers and technical founders",
  goal: "Become known for practical AI engineering",
  background: "Built an internal AI assistant for recurring support questions.\nCreated a guide for evaluating RAG systems.",
  voice: "Clear and practical",
  language: "en-IN",
};

const SAMPLE_IDEA = "I built a small AI assistant for recurring support questions. The biggest lesson was to focus on the five most common questions before trying to automate everything.";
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

function fillProfile(form, profile) {
  for (const [key, value] of Object.entries(profile)) {
    if (form.elements[key]) form.elements[key].value = value;
  }
}

async function saveProfile(body) {
  const current = state.me.profile;
  const radarChanged = body.field !== current.field || body.interests !== current.interests;
  await api("/api/profile", { method: "POST", body });
  if (radarChanged) {
    state.radar = null;
    state.insights = null;
    state.concepts = null;
  }
  state.draft = null;
  state.coach = null;
  createBuilt = false;
  await refreshMe();
}

async function runSampleDemo() {
  state.radar = null;
  let trend = null;
  let radarFailed = false;
  try {
    const radar = await api("/api/radar");
    state.radar = radar;
    trend = radar.items[0] || null;
  } catch {
    radarFailed = true;
  }
  if (!trend) {
    toast(radarFailed
      ? "The live Radar couldn't load, so we're showing a manual sample post."
      : "No fresh Radar trends yet, so we're showing a manual sample post.", true);
    startCreate({ idea: SAMPLE_IDEA, ctx: null });
  } else {
    startCreate({
      idea: SAMPLE_IDEA,
      ctx: { source: "trend", ref: trend.id, label: trend.title },
    });
  }
  await generateDraft();
}

async function trySampleProfile(form, button, status) {
  status.textContent = "";
  try {
    await busy(button, "Loading sample…", async () => {
      fillProfile(form, SAMPLE_PROFILE);
      await saveProfile(SAMPLE_PROFILE);
      await runSampleDemo();
    });
  } catch (err) {
    status.textContent = err.message;
  }
}

const VIEWS = {
  radar: renderRadar, create: renderCreate, trend: renderTrend, dub: renderDub, progress: renderProgress, profile: renderProfile,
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
  if (view !== "dub") stopDubPolling();
  VIEWS[view]();
}
window.addEventListener("hashchange", route);

function go(view) {
  if (location.hash === `#${view}`) route();
  else location.hash = view;
}

async function boot() {
  try {
    await api("/api/start", { method: "POST", body: {} }); // a private session for this browser, no account needed
    state.config = await api("/api/config");
    await refreshMe();
  } catch (err) {
    $("#boot").replaceChildren(errorCard(err.message, boot));
    return;
  }
  $("#boot").hidden = true;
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
  await generateDraft();
}

async function generateDraft() {
  cr.error.textContent = "";
  if (!cr.idea.value.trim()) { cr.error.textContent = "Add an idea first (or dictate one)."; return false; }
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
    return true;
  } catch (err) {
    cr.error.textContent = err.message;
    return false;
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
  const updatePrompt = h("textarea", {
    id: "update-prompt", class: "update-prompt", maxLength: 800,
    placeholder: "e.g. Make it shorter, add a stronger hook, or focus on the lesson.",
    "aria-label": "Additional instruction for updating this post",
  });
  const updateStatus = h("p", { class: "muted small-text", "aria-live": "polite" });
  const updatePost = h("button", { class: "btn primary", type: "button" }, "Update post");
  updatePost.addEventListener("click", async () => {
    updateStatus.className = "muted small-text";
    updateStatus.textContent = "";
    const prompt = updatePrompt.value.trim();
    if (!prompt) {
      updateStatus.className = "error small-text";
      updateStatus.textContent = "Add an instruction for the update.";
      updatePrompt.focus();
      return;
    }
    try {
      await busy(updatePost, "Updating…", async () => {
        const data = await api("/api/improve", {
          method: "POST",
          body: { content: editor.value, platform: draft.platform, prompt, draft_id: draft.draft_id },
        });
        editor.value = data.content;
        draft.content = data.content;
        draft.quality = null;
        state.coach = null;
        coachBox.hidden = true;
        updatePrompt.value = "";
        updateCounter();
      });
      updateStatus.textContent = "Post updated with your instruction.";
    } catch (err) {
      updateStatus.className = "error small-text";
      updateStatus.textContent = err.message;
    }
  });
  const updateBox = h("div", { class: "update-box" },
    h("h3", {}, "Update this post"),
    h("p", { class: "muted small-text" }, "Add an instruction for the edit. The post will keep its facts and voice."),
    updatePrompt, updateStatus, updatePost);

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
    updateBox,
    h("div", { class: "btn-row" }, coach, copy, listen, targetSelect, translate, post),
    status, audio, coachBox, logBox,
    draft.platform === "Short video script" && h("p", { class: "hint-link" }, "Recorded your video? ", h("a", { href: "#dub" }, "Dub it into other languages →"))));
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
  const manualLang = h("select", { id: "m-lang", "aria-label": "Language of the post" }, Object.entries(state.config.languages).map(([c, n]) => option(c, n, c === state.me.profile.language)));
  const manualUrl = h("input", { id: "m-url", type: "url", placeholder: "Link to your post (optional)", "aria-label": "Post link", maxLength: 500 });
  const manualGo = h("button", { class: "btn primary", type: "button" }, "Log it");
  const manualError = h("p", { class: "error", role: "alert" });
  manualGo.addEventListener("click", async () => {
    manualError.textContent = "";
    try {
      const result = await busy(manualGo, "Logging…", () => api("/api/log-post", { method: "POST", body: { platform: manualPlatform.value, language: manualLang.value, url: manualUrl.value.trim(), tz_offset: tzOffset() } }));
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
        h("label", { for: "m-platform" }, "Platform"), manualPlatform, h("label", { for: "m-lang" }, "Language"), manualLang, h("label", { for: "m-url" }, "Link"), manualUrl, manualError, h("div", { class: "btn-row" }, manualGo))),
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
  const profileEmpty = ["name", "field", "interests", "expertise", "audience", "goal", "background"]
    .every((key) => !String(p[key] || "").trim());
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
    h("label", { for: "background" }, "Background: real facts about you"),
    h("textarea", { id: "background", name: "background", class: "textarea-short", maxLength: 1500, value: p.background || "",
      placeholder: "Roles, projects, achievements, talks, education. One per line. Posts can use these facts, and nothing else about you, so only include what's true. Importing your resume fills this in." }),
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
      await busy(save, "Saving…", () => saveProfile(body));
      toast("Profile saved");
      go("radar");
    } catch (err) { error.textContent = err.message; }
  });
  const sample = h("button", { class: "btn primary", type: "button" }, "Try a sample profile");
  const sampleStatus = h("p", { class: "error", role: "alert" });
  sample.addEventListener("click", () => trySampleProfile(form, sample, sampleStatus));
  const firstRun = profileEmpty && h("div", { class: "card first-run" },
    h("p", { class: "first-run-copy" }, "PostMoreOnline turns your field, interests and real experience into a fresh Radar and posts that sound like you."),
    h("ol", { class: "first-run-steps" },
      h("li", {}, "Fill your field"),
      h("li", {}, "Check Radar"),
      h("li", {}, "Write a post")),
    h("div", { class: "btn-row" }, sample),
    h("p", { class: "muted small-text" }, "No typing needed: load a realistic example, see the live Radar, and generate a draft."),
    sampleStatus);
  root.replaceChildren(
    h("div", { class: "page-head" }, h("div", {}, h("h2", {}, "Your brand profile"),
      h("p", { class: "muted" }, "Everything the Radar and your posts are built around. Only the facts you put here are used; nothing gets invented."))),
    firstRun,
    importCard(form),
    form);
}

const PROFILE_FIELDS = { name: "name", field: "field", interests: "interests", expertise: "expertise", background: "background" };

function importCard(form) {
  const file = h("input", { id: "resume-file", type: "file", accept: ".pdf,.png,.jpg,.jpeg,.docx,application/pdf,image/png,image/jpeg", "aria-label": "Resume file" });
  const overwrite = h("input", { id: "resume-overwrite", type: "checkbox" });
  const status = h("p", { class: "muted small-text", "aria-live": "polite" });
  const go = h("button", { class: "btn primary", type: "button" }, "Read my resume");
  go.addEventListener("click", async () => {
    const chosen = file.files[0];
    status.className = "muted small-text";
    if (!chosen) { status.textContent = "Choose a PDF, image or Word file first."; return; }
    if (chosen.size > 8_000_000) { status.textContent = "That file is over 8 MB."; return; }
    try {
      const { job } = await busy(go, "Uploading…", () => api(`/api/import-document?name=${encodeURIComponent(chosen.name)}`, {
        method: "POST", raw: chosen, type: chosen.type || "application/octet-stream",
      }));
      status.textContent = "Sarvam Document AI is reading your file…";
      go.disabled = true;
      const suggestions = await pollImport(job);
      const filled = [], kept = [];
      for (const [key, value] of Object.entries(suggestions)) {
        const input = form.elements[PROFILE_FIELDS[key]];
        if (!input || !value) continue;
        if (input.value.trim() && !overwrite.checked) kept.push(key);
        else { input.value = value; filled.push(key); }
      }
      status.className = "ok small-text";
      status.textContent = (filled.length ? `Filled in: ${filled.join(", ")}. ` : "Nothing new to fill in. ")
        + (kept.length ? `Kept what you already had for: ${kept.join(", ")}. ` : "")
        + "Review everything, then click Save profile.";
    } catch (err) {
      status.className = "error small-text";
      status.textContent = err.message;
    } finally {
      go.disabled = false;
    }
  });
  return h("div", { class: "card import-card" },
    h("h3", {}, "Import from your resume (optional)"),
    h("p", { class: "muted small-text" }, "Upload a resume, CV or portfolio and Sarvam Document AI will pull out your field, topics, expertise and background. We only ask for professional details, never contact info. Nothing is saved until you click Save profile. We don't keep the file, but Sarvam retains processed documents for about 8 days."),
    h("div", { class: "btn-row" }, file, go),
    h("label", { class: "check-line", for: "resume-overwrite" }, overwrite, h("span", {}, "Replace fields I've already filled in")),
    status);
}

async function pollImport(job) {
  for (let attempt = 0; attempt < 40; attempt++) {
    await new Promise((resolve) => setTimeout(resolve, attempt === 0 ? 1500 : 2500));
    const data = await api(`/api/import-status?job=${encodeURIComponent(job)}`);
    if (data.status === "completed") return data.profile;
  }
  throw new Error("That's taking longer than expected. Please try again.");
}

/* ---------- Dub ---------- */
let dubBuilt = false;
let dubTimer = null;
const dv = {};

let dubToken = 0;
function stopDubPolling() { dubToken++; clearTimeout(dubTimer); dubTimer = null; }

function guessMime(file) {
  if (file.type) return file.type;
  const ext = file.name.split(".").pop().toLowerCase();
  return { mkv: "video/x-matroska", mov: "video/quicktime", avi: "video/x-msvideo", flv: "video/x-flv", wmv: "video/x-ms-wmv", webm: "video/webm", wav: "audio/wav", mp3: "audio/mpeg", m4a: "audio/mp4" }[ext] || (["mp4", "m4v"].includes(ext) ? "video/mp4" : "audio/mpeg");
}

function renderDub() {
  const root = $("#view-dub");
  if (!state.config.dub.enabled) return root.replaceChildren(h("div", { class: "card empty" }, h("h3", {}, "Dubbing is turned off on this demo")));
  if (!dubBuilt) buildDub(root);
  loadDubs();
  if (dv.current) watchDub(dv.current.dub, dv.current.name); // resume a job that was still running
}

function buildDub(root) {
  const cfg = state.config.dub;
  dv.file = h("input", { id: "dub-file", type: "file", accept: "video/*,audio/*,.mkv,.flv,.wmv,.m4a" });
  dv.fileInfo = h("p", { class: "muted small-text", "aria-live": "polite" });
  dv.source = h("select", { id: "dub-source" }, option("auto", "Detect automatically"), Object.entries(cfg.languages).map(([c, n]) => option(c, n, c === "en-IN")));
  dv.targets = Object.entries(cfg.languages).map(([code, name]) => {
    const box = h("input", { type: "checkbox", value: code, checked: code === "hi-IN" });
    box.addEventListener("change", () => limitTargets(box));
    return h("label", {}, box, name);
  });
  dv.exports = Object.entries(cfg.exports).map(([code, name]) => h("label", {}, h("input", { type: "checkbox", value: code, checked: code !== "audio" }), name));
  dv.voice = h("select", { id: "dub-voice" }, option("clone", "Keep my own voice (voice cloning)"), cfg.voices.map((v) => option(v, `Preset voice: ${v}`)));
  dv.speakers = h("select", { id: "dub-speakers" }, option("1", "1 speaker"), option("2", "2 speakers"), option("3", "3 speakers"), option("4", "4 speakers"), option("-1", "Not sure (detect)"));
  dv.consent = h("input", { id: "dub-consent", type: "checkbox" });
  dv.estimate = h("p", { class: "estimate", "aria-live": "polite" }, "Choose a file to see the estimated cost.");
  dv.error = h("p", { class: "error", role: "alert" });
  dv.go = h("button", { class: "btn primary wide", type: "submit" }, "Start dubbing");
  dv.job = h("div");
  dv.recent = h("div");
  dv.duration = null;

  dv.file.addEventListener("change", onDubFile);
  for (const el of [...dv.targets, dv.source]) el.addEventListener("change", updateEstimate);
  dv.voice.addEventListener("change", () => { dv.speakers.disabled = dv.voice.value !== "clone"; });

  const form = h("form", { class: "card dub-form", novalidate: true, onsubmit: onDubSubmit },
    h("label", { for: "dub-file" }, "Your recording (video or audio)"),
    dv.file, dv.fileInfo,
    h("div", { class: "grid two" },
      h("div", {}, h("label", { for: "dub-source" }, "Language spoken in the recording"), dv.source),
      h("div", {}, h("label", { for: "dub-voice" }, "Voice"), dv.voice, h("label", { for: "dub-speakers" }, "Speakers in the recording"), dv.speakers)),
    h("label", {}, `Dub into (up to ${cfg.max_targets})`), h("div", { class: "opt-grid" }, dv.targets),
    h("label", {}, "Get"), h("div", { class: "opt-grid" }, dv.exports),
    dv.estimate,
    h("label", { class: "consent", for: "dub-consent" }, dv.consent, h("span", {}, "I have the right to dub this recording. It's my own voice, or every speaker has given me permission to have their voice cloned and translated.")),
    dv.error, dv.go);

  root.replaceChildren(
    h("div", { class: "page-head" }, h("div", {}, h("h2", {}, "Dub your video"),
      h("p", { class: "muted" }, "Record once, reach everyone. Sarvam Dubbing translates your video or audio into other Indian languages and keeps your own voice."))),
    h("div", { class: "grid two" }, form, h("div", {}, dv.job,
      h("div", { class: "card" }, h("h3", {}, "How it works"),
        h("ol", { class: "small-text" },
          h("li", {}, "Pick your recording, the languages, and what you want back."),
          h("li", {}, "We upload it to Sarvam; dubbing takes a few minutes."),
          h("li", {}, "Download each language, post it, then log it here. Posting in a second language earns the Polyglot badge."))),
        h("p", { class: "muted small-text" }, `Dubbing is billed by Sarvam at about ₹${cfg.rupees_per_minute} per minute of your recording, per language. Limits here: ${cfg.max_seconds} seconds and ${cfg.max_mb} MB per recording, and ${cfg.daily_limit} jobs per 24 hours.`))),
    h("div", { class: "card" }, h("h3", {}, "Recent dubs"), dv.recent));
  dubBuilt = true;
}

function limitTargets(changed) {
  const max = state.config.dub.max_targets;
  const checked = dv.targets.map((l) => l.querySelector("input")).filter((i) => i.checked);
  if (checked.length > max) { changed.checked = false; toast(`Choose up to ${max} languages per job`); }
  updateEstimate();
}

function onDubFile() {
  const file = dv.file.files[0];
  dv.duration = null;
  dv.error.textContent = "";
  if (!file) { dv.fileInfo.textContent = ""; return updateEstimate(); }
  const mb = (file.size / 1e6).toFixed(1);
  const max = state.config.dub.max_mb;
  if (file.size > max * 1e6) {
    dv.fileInfo.textContent = `${file.name} is ${mb} MB, over the ${max} MB limit.`;
    dv.fileInfo.className = "error small-text";
    return updateEstimate();
  }
  dv.fileInfo.className = "muted small-text";
  dv.fileInfo.textContent = `${file.name}, ${mb} MB. Reading length…`;
  const probe = document.createElement(file.type.startsWith("audio/") ? "audio" : "video");
  const url = URL.createObjectURL(file);
  probe.preload = "metadata";
  probe.onloadedmetadata = () => {
    dv.duration = Number.isFinite(probe.duration) ? probe.duration : null;
    URL.revokeObjectURL(url);
    dv.fileInfo.textContent = `${file.name}, ${mb} MB${dv.duration ? `, ${Math.floor(dv.duration / 60)}:${String(Math.round(dv.duration % 60)).padStart(2, "0")} long` : ""}`;
    updateEstimate();
  };
  probe.onerror = () => { URL.revokeObjectURL(url); dv.fileInfo.textContent = `${file.name}, ${mb} MB (couldn't read its length, so the estimate is unavailable)`; updateEstimate(); };
  probe.src = url;
}

function selected(list) { return list.map((l) => l.querySelector("input")).filter((i) => i.checked).map((i) => i.value); }

function updateEstimate() {
  const languages = selected(dv.targets).length;
  dv.estimate.className = "estimate";
  if (!dv.duration) { dv.estimate.textContent = "Choose a file to see the estimated cost."; return; }
  if (dv.duration > state.config.dub.max_seconds + 1) {
    dv.estimate.className = "estimate over";
    dv.estimate.textContent = `This recording is too long. The limit is ${state.config.dub.max_seconds} seconds.`;
    return;
  }
  const rupees = Math.ceil(dv.duration) / 60 * state.config.dub.rupees_per_minute * languages;
  dv.estimate.textContent = `Estimated cost: about ₹${rupees.toFixed(2)} (${Math.ceil(dv.duration)} s × ${languages} language${languages === 1 ? "" : "s"}, at ₹${state.config.dub.rupees_per_minute}/min).`;
}

let pendingUpload = null; // a created job whose upload failed, so the user can retry without making (and counting) another job

async function onDubSubmit(event) {
  event.preventDefault();
  dv.error.textContent = "";
  const file = dv.file.files[0];
  if (!file) { dv.error.textContent = "Choose a recording first."; return; }
  if (file.size > state.config.dub.max_mb * 1e6) { dv.error.textContent = `That file is over the ${state.config.dub.max_mb} MB limit.`; return; }
  if (dv.duration > state.config.dub.max_seconds + 1) { dv.error.textContent = `Choose a recording of ${state.config.dub.max_seconds} seconds or less.`; return; }
  const targets = selected(dv.targets), exports = selected(dv.exports);
  if (!targets.length) { dv.error.textContent = "Choose at least one language."; return; }
  if (!exports.length) { dv.error.textContent = "Choose at least one output."; return; }
  if (!dv.consent.checked) { dv.error.textContent = "Please confirm you have the right to dub this recording."; return; }
  try {
    let dub = pendingUpload && pendingUpload.file === file ? pendingUpload.dub : null;
    if (!dub) {
      dub = (await busy(dv.go, "Creating job…", () => api("/api/dub/create", { method: "POST", body: {
        name: file.name, source_language: dv.source.value, targets, exports, voice: dv.voice.value,
        speakers: Number(dv.speakers.value), consent: true,
      } }))).dub;
    }
    pendingUpload = { dub, file };
    dv.go.disabled = true;
    await uploadMedia(dub, file);
    pendingUpload = null;
    dv.consent.checked = false; // consent is per recording, so ask again for the next one
    dv.file.value = "";
    dv.duration = null;
    dv.fileInfo.textContent = "";
    updateEstimate();
    watchDub(dub, file.name);
    loadDubs();
  } catch (err) {
    if (err.rejected) pendingUpload = null; // the server refused this file, so sending it again won't help
    dv.error.textContent = err.message + (pendingUpload ? " Click Start dubbing to retry the upload (this won't create another job)." : "");
  } finally {
    dv.go.disabled = false;
    dv.go.textContent = "Start dubbing";
  }
}

function uploadMedia(dub, file) {
  return new Promise((resolve, reject) => {
    const xhr = new XMLHttpRequest();
    xhr.open("POST", `/api/dub/upload?dub=${dub}`);
    xhr.setRequestHeader("Content-Type", guessMime(file));
    xhr.upload.onprogress = (e) => {
      if (e.lengthComputable) dv.go.textContent = `Uploading… ${Math.round((e.loaded / e.total) * 100)}%`;
    };
    xhr.upload.onload = () => { dv.go.textContent = "Starting dub…"; };
    xhr.onerror = () => reject(new Error("The upload didn't finish. Check your connection."));
    xhr.onload = () => {
      let data = {};
      try { data = JSON.parse(xhr.responseText); } catch { /* not JSON */ }
      if (xhr.status >= 200 && xhr.status < 300) resolve(data);
      else reject(Object.assign(new Error(data.error || "Upload failed"), { rejected: xhr.status >= 400 && xhr.status < 500 }));
    };
    xhr.send(file);
  });
}

function watchDub(dub, name) {
  stopDubPolling();
  const mine = dubToken;
  dv.current = { dub, name };
  dv.job.replaceChildren(h("div", { class: "card" }, h("h3", {}, name || "Dubbing job"), h("p", { class: "muted" }, h("span", { class: "spinner" }), "Starting…")));
  let failures = 0;
  const started = Date.now();
  const tick = async () => {
    if (mine !== dubToken) return;
    try {
      const data = await api(`/api/dub/status?dub=${dub}`);
      if (mine !== dubToken) return; // the user left this tab or opened another job
      failures = 0;
      paintDubJob(dub, name, data);
      if (data.ready) { dv.current = null; return; }
      if (Date.now() - started > 30 * 60_000) { toast("Still working. Open this job from Recent dubs later.", true); return; }
    } catch (err) {
      if (++failures >= 3) { dv.job.replaceChildren(errorCard(err.message, () => watchDub(dub, name))); return; }
    }
    dubTimer = setTimeout(tick, 8000);
  };
  tick();
}

function paintDubJob(dub, name, data) {
  const labels = state.config.dub.exports;
  const failed = data.status === "failed";
  const working = !data.ready;
  const step = ["completed", "partial_failure"].includes(data.status) && working ? "Preparing your files…" : data.step || data.status;
  const rows = data.languages.map((language) => {
    const platform = h("select", { "aria-label": `Where you posted the ${state.config.languages[language.language]} version` },
      ["Instagram", "LinkedIn", "X", "Short video script"].map((p) => option(p, p)));
    const log = h("button", { class: "btn small", type: "button" }, "I posted this");
    log.addEventListener("click", async () => {
      try {
        const result = await busy(log, "Logging…", () => api("/api/log-post", { method: "POST", body: { platform: platform.value, language: language.language, tz_offset: tzOffset() } }));
        log.textContent = "Logged ✓";
        log.disabled = true;
        await refreshMe();
        showReward(result);
      } catch (err) { toast(err.message, true); }
    });
    return h("div", { class: "lang-result" },
      h("span", { class: "name" }, state.config.languages[language.language] || language.language),
      language.downloads.map((d) => h("a", { href: d.url, target: "_blank", rel: "noopener noreferrer" }, `${labels[d.type] || d.type} ↗`)),
      language.pending > 0 && h("span", { class: "muted small-text" }, `${language.pending} file${language.pending === 1 ? "" : "s"} still rendering…`),
      language.downloads.length > 0 && h("span", { class: "btn-row" }, platform, log));
  });
  dv.job.replaceChildren(h("div", { class: "card" },
    h("h3", {}, name || "Dubbing job"),
    failed ? h("p", { class: "error" }, data.error || "Dubbing failed. You can try again with a different file.")
      : h("div", {},
        h("p", { class: "muted" }, working && h("span", { class: "spinner" }), data.status === "partial_failure" && !working ? "Some languages finished and some didn't." : step, working && data.progress < 100 ? ` (${data.progress}%)` : ""),
        working && data.progress < 100 && meter(data.progress)),
    rows.length > 0 && h("div", {}, rows),
    h("p", { class: "muted small-text" }, "Download links expire after about 24 hours, so save your files.")));
}

async function loadDubs() {
  try {
    const { dubs } = await api("/api/dubs");
    dv.recent.replaceChildren(dubs.length
      ? h("ul", { class: "recent-drafts" }, dubs.map((d) => {
        const item = h("button", { type: "button" }, h("b", {}, d.name), " · ", d.targets.map((t) => state.config.languages[t] || t).join(", "), " · ",
          timeAgo(d.created_at.replace(" ", "T") + "Z"), !d.started ? " · upload not finished" : "");
        item.addEventListener("click", () => d.started ? watchDub(d.id, d.name) : toast("That job never received its recording. Start a new one.", true));
        return h("li", {}, item);
      }))
      : h("p", { class: "muted" }, "No dubs yet."));
  } catch { /* optional */ }
}

boot();
