"""Prompts and result shaping for the creative features (all powered by Sarvam)."""

from . import sarvam
from .config import PLATFORMS

HONESTY = (
    "STRICT FACT RULE: use only facts stated in the creator profile and the creator's own text. "
    "Do not invent backstory, struggles, turning points, before/after results, numbers, timelines "
    "(such as 'for years'), clients, credentials, quotes or feelings the creator did not state. "
    "If the input is thin, write a shorter post built on the point they actually made and close with "
    "a question for the audience, rather than embellishing."
)


def _text(value, limit: int = 600) -> str:
    return value.strip()[:limit] if isinstance(value, str) else ""


def _list(value, limit: int = 8) -> list:
    return value[:limit] if isinstance(value, list) else []


def brief(profile: dict) -> str:
    return (
        f"- Name: {profile.get('name') or 'Not provided'}\n"
        f"- Field: {profile.get('field') or 'Not provided'}\n"
        f"- Other interests: {profile.get('interests') or 'Not provided'}\n"
        f"- Expertise: {profile.get('expertise') or 'Not provided'}\n"
        f"- Background (facts from the creator's own resume): {profile.get('background') or 'Not provided'}\n"
        f"- Audience: {profile.get('audience') or 'Not provided'}\n"
        f"- Goal: {profile.get('goal') or 'Not provided'}\n"
        f"- Voice: {profile.get('voice') or 'Clear and practical'}"
    )


def generate_post(profile: dict, idea: str, post_type: str, platform: str, tone: str, context: str = "", avoid: str = "") -> str:
    system = (
        "You are a personal-brand ghostwriter. Write in the creator's own first-person voice so the "
        "post sounds like a real person, not marketing copy. Open with a strong hook and make one clear "
        f"point. {HONESTY} Output only the finished post, with no preface or notes."
    )
    user = (
        f"Write a {tone.lower()} \"{post_type}\" post for {platform}.\n"
        f"Format: {PLATFORMS[platform]}\n\n"
        f"Creator profile:\n{brief(profile)}\n\n"
        + (f"Trend context (only the headline is known; do not claim details beyond it, "
           f"and add the creator's own angle):\n{context}\n\n" if context else "")
        + f"What the creator wants to share:\n{idea}"
        + (f"\n\nIMPORTANT: {avoid}" if avoid else "")
    )
    return sarvam.chat(system, user, temperature=0.75)


# Two separate questions work much better than one broad one (measured on example posts):
#   "invented": backstory, struggles, results, numbers   -> invented 0.91-0.96, faithful 0.03
#   "method":   made-up actions, techniques, causes      -> invented 0.54-0.87, faithful 0.03-0.07
# Merging them into one wording weakened both, so each keeps its own threshold.
FABRICATION_QUESTIONS = {
    "invented": (0.5, "Does the post claim any personal experience, past belief, struggle, outcome, "
                 "timeline or number that is NOT stated in creator_profile or creator_input? "
                 "Restating the creator's input does not count."),
    "method": (0.4, "Does the post say the creator took specific actions, used specific methods or techniques, "
               "or had specific reasons or causes for a result, that are NOT stated in creator_profile or "
               "creator_input? The creator's stated results and general advice or opinions do not count; "
               "only made-up specifics about what they actually did or why it worked."),
}


# Stock "fake backstory" openers that language models reach for. Observed repeatedly in real output
# and not always caught by the model check, so they are matched directly. A phrase only counts as
# invented if the creator did not write it themselves.
BACKSTORY_PHRASES = (
    "i used to think", "i used to believe", "i used to assume", "i hit a wall", "then i hit a wall",
    "for years i", "i spent years", "i struggled for", "i almost quit", "i failed", "i was wrong about",
)


def stock_backstory(post: str, creator_text: str) -> str | None:
    """Return the first stock backstory phrase in the post that the creator did not supply."""
    lowered, supplied = post.lower(), creator_text.lower()
    return next((p for p in BACKSTORY_PHRASES if p in lowered and p not in supplied), None)


def invents_details(profile: dict, idea: str, context: str, post: str) -> bool | None:
    """True if the post states details the creator never gave; None if the check could not run."""
    if stock_backstory(post, f"{brief(profile)}\n{idea}\n{context}"):
        return True
    try:
        answers = sarvam.decide(
            {"creator_profile": brief(profile), "creator_input": idea, "trend_headline": context or None, "post": post},
            {key: {"type": "noul", "instructions": text} for key, (_, text) in FABRICATION_QUESTIONS.items()},
        )
        return any(float(answers[key].noul) >= limit for key, (limit, _) in FABRICATION_QUESTIONS.items())
    except sarvam.SarvamError:
        return None


def generate_checked(profile: dict, idea: str, post_type: str, platform: str, tone: str, context: str = "") -> tuple[str, str]:
    """Generate a post and verify it against the creator's own words. Returns (post, status).

    status is "verified", "flagged" (still invents details after one retry) or "unchecked".
    """
    avoid = ""
    post = ""
    for _ in range(2):
        post = generate_post(profile, idea, post_type, platform, tone, context, avoid)
        invented = invents_details(profile, idea, context, post)
        if invented is None:
            return post, "unchecked"
        if not invented:
            return post, "verified"
        avoid = (
            "Your previous draft invented details. Rewrite using ONLY what the creator wrote. Do not add made-up "
            "personal history, struggles, numbers, or HOW or WHY something worked (methods, steps, causes) "
            "unless the creator stated it. Keep it shorter if needed."
        )
    return post, "flagged"


COACH_QUESTIONS = {
    "hook": {
        "type": "noul",
        "instructions": "Does the opening line make a reader want to keep reading?",
    },
    "specific": {
        "type": "noul",
        "instructions": "Does the post contain a concrete detail, example or takeaway rather than only generic advice?",
    },
    "action": {
        "type": "noul",
        "instructions": "Does the post end with a clear call to action or a question that invites replies?",
    },
    "human": {
        "type": "noul",
        "instructions": "Does it sound like a real person sharing a genuine experience, not generic AI-written marketing copy?",
    },
    "quality": {
        "type": "score",
        "instructions": "Rate the overall quality of this social media post for engagement and clarity.",
        "criteria": ["Poor", "Weak", "Okay", "Good", "Excellent"],
    },
}

CHECK_LABELS = {
    "hook": ("Strong hook", "Rewrite the first line so it creates curiosity or states a bold point."),
    "specific": ("Specific detail", "Add one concrete example, number from your own experience, or takeaway."),
    "action": ("Clear call to action", "End with a question or a clear next step for readers."),
    "human": ("Sounds human", "Add a personal detail or opinion so it reads like you, not a template."),
}


def coach(content: str) -> dict:
    """Score a draft with Sarvam's Decisions API; every answer comes with a probability."""
    answers = sarvam.decide(content[:4000], COACH_QUESTIONS)
    checks = []
    for key, (label, tip) in CHECK_LABELS.items():
        probability = float(answers[key].noul)
        checks.append({"id": key, "label": label, "pass": probability >= 0.5, "probability": round(probability, 2), "tip": tip})
    quality = round(float(answers["quality"].score) + 1, 1)  # 0-4 expected value -> 1-5
    return {"quality": quality, "checks": checks}


def improve(content: str, platform: str, failing: list[str], prompt: str = "") -> str:
    fixes = "\n".join(f"- {CHECK_LABELS[k][1]}" for k in failing if k in CHECK_LABELS) or "- Tighten the writing and sharpen the hook."
    instruction = f"Creator's additional instruction:\n{prompt.strip()}" if prompt.strip() else f"Improve these weaknesses:\n{fixes}"
    if prompt.strip() and failing:
        instruction += f"\n\nAlso address these quality weaknesses:\n{fixes}"
    system = (
        "You are an editor. Improve the post while keeping the creator's meaning, voice and facts. "
        f"Follow the creator's additional instruction. {HONESTY} Output only the revised post."
    )
    user = f"Platform format: {PLATFORMS[platform]}\n\n{instruction}\n\nPost:\n{content}"
    return sarvam.chat(system, user, temperature=0.6)


def _headlines(items: list[dict], limit: int = 14) -> str:
    return "\n".join(
        f"{n}. {item['title']} ({item['source']}"
        + (f", {len(item['covered_by'])} outlets" if len(item.get("covered_by", [])) > 1 else "")
        + ")"
        for n, item in enumerate(items[:limit], 1)
    )


def insights(profile: dict, items: list[dict]) -> dict:
    """Explain what the current headlines mean for this creator."""
    data = sarvam.chat_json(
        "You are a social media trend analyst helping a new creator build a personal brand. "
        "Use only the headlines provided; do not invent events or statistics.",
        f"Creator profile:\n{brief(profile)}\n\nCurrent headlines in their field:\n{_headlines(items)}\n\n"
        "Return JSON: {\"summary\": one sentence on the mood of the field right now, "
        "\"themes\": [3 or 4 objects {\"name\": short theme name, \"why_trending\": one sentence, "
        "\"your_angle\": a specific take THIS creator could credibly share, "
        "\"hook\": a ready-to-use first line, \"items\": [headline numbers it covers]}], "
        "\"whitespace\": [2 or 3 angles nobody in these headlines is covering that this creator could own]}",
    )
    themes = []
    for theme in _list(data.get("themes"), 4):
        if isinstance(theme, dict):
            themes.append(
                {
                    "name": _text(theme.get("name"), 80),
                    "why_trending": _text(theme.get("why_trending")),
                    "your_angle": _text(theme.get("your_angle")),
                    "hook": _text(theme.get("hook")),
                    "items": [n for n in _list(theme.get("items"), 6) if isinstance(n, int)],
                }
            )
    return {
        "summary": _text(data.get("summary")),
        "themes": [t for t in themes if t["name"]],
        "whitespace": [_text(w, 300) for w in _list(data.get("whitespace"), 3) if isinstance(w, str)],
    }


def start_trends(profile: dict, items: list[dict]) -> list[dict]:
    """Invent original trend concepts (a format, hashtag and 7-day series) the creator can launch."""
    def ask() -> dict:
        return sarvam.chat_json(
            "You are a creative strategist who helps new creators start their own trends instead of only "
            "following others. Concepts must be original, repeatable, and easy for other people to join. "
            f"{HONESTY}",
            f"Creator profile:\n{brief(profile)}\n\nWhat is already being talked about (avoid copying it; "
            f"find the gap):\n{_headlines(items)}\n\n"
            "Return JSON with EXACTLY 3 different concepts (not 1 or 2): {\"concepts\": [3 objects {\"name\": catchy trend name, "
            "\"hashtag\": one short hashtag starting with #, \"pitch\": one sentence, "
            "\"format\": the repeatable post format, \"hook\": a ready-to-use first line, "
            "\"why_it_can_catch_on\": one sentence on why others would join, "
            "\"gap\": what is missing in the current conversation that this fills, "
            "\"series\": [7 strings, one post idea per day for 7 days]}]}",
            temperature=0.9,
        )
    data = ask()
    for _ in range(2):  # the model sometimes returns a single concept; ask again for the full set
        if len(_list(data.get("concepts"), 3)) >= 3:
            break
        retry = ask()
        if len(_list(retry.get("concepts"), 3)) > len(_list(data.get("concepts"), 3)):
            data = retry
    concepts = []
    for concept in _list(data.get("concepts"), 3):
        if not isinstance(concept, dict) or not _text(concept.get("name")):
            continue
        hashtag = _text(concept.get("hashtag"), 40).replace(" ", "")
        concepts.append(
            {
                "name": _text(concept.get("name"), 80),
                "hashtag": hashtag if hashtag.startswith("#") else f"#{hashtag}" if hashtag else "",
                "pitch": _text(concept.get("pitch")),
                "format": _text(concept.get("format")),
                "hook": _text(concept.get("hook")),
                "why_it_can_catch_on": _text(concept.get("why_it_can_catch_on")),
                "gap": _text(concept.get("gap")),
                "series": [_text(s, 240) for s in _list(concept.get("series"), 7) if isinstance(s, str)],
            }
        )
    if not concepts:
        raise sarvam.SarvamError("Sarvam did not produce any trend ideas; try again")
    return concepts
