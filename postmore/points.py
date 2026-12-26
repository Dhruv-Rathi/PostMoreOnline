"""Points, streaks, badges and leaderboards.

Scoring rules (the single source of truth; the UI reads RULES from here):
  * +10 for every post you log, up to 2 scoring posts per day.
  * Streak bonus on the first post of a day: +2 x streak days (capped at 7 days, so +14).
  * Weekly consistency: +20 when you post on 3 different days in a week, +30 more at 5 days.
  * Quality bonus: +5 when the Decisions-API coach rates the draft 4.0/5 or higher.
  * Trend bonus: +5 for riding a trend from the Radar, +10 for launching your own trend.
Posts are self-reported (there is no social-network verification), so the daily cap and
one-draft-one-post rule keep the system honest.
"""

import json
import sqlite3
from datetime import date, datetime, timedelta, timezone
from urllib.parse import urlparse

BASE_POINTS = 10
DAILY_CAP = 2
STREAK_STEP = 2
STREAK_CAP = 7
QUALITY_THRESHOLD = 4.0
QUALITY_BONUS = 5
SOURCE_BONUS = {"trend": 5, "starter": 10}
WEEK_BONUSES = {3: 20, 5: 30}

LEVELS = [(0, "Spark"), (100, "Creator"), (300, "Voice"), (700, "Influencer"), (1500, "Icon")]

BADGES = {
    "first_post": ("First Post", "Log your first post"),
    "ten_posts": ("Ten Down", "Log 10 posts"),
    "streak_3": ("3-Day Streak", "Post 3 days in a row"),
    "streak_7": ("Week Streak", "Post 7 days in a row"),
    "weekly_warrior": ("Weekly Warrior", "Post on 5 different days in one week"),
    "trend_rider": ("Trend Rider", "Log 3 posts inspired by the Radar"),
    "trendsetter": ("Trendsetter", "Log a post from your own trend concept"),
    "polyglot": ("Polyglot", "Post in 2 different languages"),
    "quality_writer": ("Quality Writer", "Get 3 posts rated 4.0 or higher"),
}

RULES = [
    {"label": "Log a post", "points": f"+{BASE_POINTS}", "detail": f"Up to {DAILY_CAP} scoring posts per day"},
    {"label": "Daily streak", "points": f"+{STREAK_STEP}/day", "detail": f"Per streak day on your first post of the day, up to {STREAK_CAP} days"},
    {"label": "3 days in a week", "points": f"+{WEEK_BONUSES[3]}", "detail": "Once per week"},
    {"label": "5 days in a week", "points": f"+{WEEK_BONUSES[5]}", "detail": "Once per week, on top of the 3-day bonus"},
    {"label": "Quality post", "points": f"+{QUALITY_BONUS}", "detail": f"Coach rates the draft {QUALITY_THRESHOLD}/5 or higher"},
    {"label": "Ride a trend", "points": f"+{SOURCE_BONUS['trend']}", "detail": "Post created from a Radar trend"},
    {"label": "Start a trend", "points": f"+{SOURCE_BONUS['starter']}", "detail": "Post created from your own trend concept"},
]


# --- pure rules -------------------------------------------------------------------------


def current_streak(dates: set[str], today: str) -> int:
    """Consecutive days with a post, ending today (or yesterday, so a streak survives until midnight)."""
    day = date.fromisoformat(today)
    if day.isoformat() not in dates:
        day -= timedelta(days=1)
    count = 0
    while day.isoformat() in dates:
        count += 1
        day -= timedelta(days=1)
    return count


def best_streak(dates: set[str]) -> int:
    best = run = 0
    previous = None
    for text in sorted(dates):
        day = date.fromisoformat(text)
        run = run + 1 if previous and day - previous == timedelta(days=1) else 1
        best = max(best, run)
        previous = day
    return best


def week_key(day: str) -> str:
    year, week, _ = date.fromisoformat(day).isocalendar()
    return f"{year}-W{week:02d}"


def week_days(dates: set[str], today: str) -> int:
    key = week_key(today)
    return sum(1 for d in dates if week_key(d) == key)


def compute_award(
    *,
    prior_dates: set[str],
    counted_today: int,
    today: str,
    source: str,
    quality: float | None,
    week_awards: set[str],
) -> dict:
    """Work out the points for one new post. `week_awards` holds weekly bonus keys already paid."""
    if counted_today >= DAILY_CAP:
        return {
            "counted": False,
            "points": 0,
            "items": [{"label": f"Daily limit reached ({DAILY_CAP} scoring posts per day)", "points": 0}],
            "streak": current_streak(prior_dates, today),
            "week_days": week_days(prior_dates, today),
            "new_week_keys": [],
        }
    items = [{"label": "Post logged", "points": BASE_POINTS}]
    new_week_keys: list[str] = []
    dates = prior_dates | {today}
    streak = current_streak(dates, today)
    if today not in prior_dates:
        if streak >= 2:
            items.append({"label": f"{streak}-day streak", "points": STREAK_STEP * min(streak, STREAK_CAP)})
        days = week_days(dates, today)
        for threshold, bonus in WEEK_BONUSES.items():
            key = f"week:{week_key(today)}:{threshold}"
            if days >= threshold and key not in week_awards:
                items.append({"label": f"Posted {threshold} days this week", "points": bonus})
                new_week_keys.append(key)
    if quality is not None and quality >= QUALITY_THRESHOLD:
        items.append({"label": "Quality post", "points": QUALITY_BONUS})
    if source in SOURCE_BONUS:
        items.append({"label": "Riding a trend" if source == "trend" else "Starting a trend", "points": SOURCE_BONUS[source]})
    return {
        "counted": True,
        "points": sum(item["points"] for item in items),
        "items": items,
        "streak": streak,
        "week_days": week_days(dates, today),
        "new_week_keys": new_week_keys,
    }


def level_for(points: int) -> dict:
    index = max(i for i, (floor, _) in enumerate(LEVELS) if points >= floor)
    floor, name = LEVELS[index]
    if index + 1 < len(LEVELS):
        next_floor, next_name = LEVELS[index + 1]
        return {"name": name, "next": next_name, "floor": floor, "ceiling": next_floor,
                "progress": round((points - floor) / (next_floor - floor), 3)}
    return {"name": name, "next": None, "floor": floor, "ceiling": None, "progress": 1.0}


# --- database layer ---------------------------------------------------------------------


def local_today(tz_offset_minutes: int, now: datetime | None = None) -> str:
    """Local calendar date for a browser's getTimezoneOffset() value (minutes behind UTC)."""
    now = now or datetime.now(timezone.utc)
    return (now - timedelta(minutes=tz_offset_minutes)).date().isoformat()


def clamp_offset(value) -> int:
    try:
        return max(-840, min(840, int(value)))
    except (TypeError, ValueError):
        return 0


def _stats_inputs(conn: sqlite3.Connection, user_id: int) -> dict:
    rows = conn.execute(
        "SELECT p.local_date, p.source, p.language, d.quality FROM posts p "
        "LEFT JOIN drafts d ON d.id = p.draft_id WHERE p.user_id = ? AND p.counted = 1",
        (user_id,),
    ).fetchall()
    return {
        "dates": {r["local_date"] for r in rows},
        "total": len(rows),
        "trend_posts": sum(1 for r in rows if r["source"] == "trend"),
        "starter_posts": sum(1 for r in rows if r["source"] == "starter"),
        "languages": {r["language"] for r in rows},
        "quality_posts": sum(1 for r in rows if r["quality"] is not None and r["quality"] >= QUALITY_THRESHOLD),
    }


def _earned_badges(conn: sqlite3.Connection, user_id: int, data: dict) -> set[str]:
    best = best_streak(data["dates"])
    earned = set()
    checks = {
        "first_post": data["total"] >= 1,
        "ten_posts": data["total"] >= 10,
        "streak_3": best >= 3,
        "streak_7": best >= 7,
        "trend_rider": data["trend_posts"] >= 3,
        "trendsetter": data["starter_posts"] >= 1,
        "polyglot": len(data["languages"]) >= 2,
        "quality_writer": data["quality_posts"] >= 3,
        "weekly_warrior": bool(
            conn.execute("SELECT 1 FROM awards WHERE user_id = ? AND key LIKE 'week:%:5'", (user_id,)).fetchone()
        ),
    }
    for code, ok in checks.items():
        if ok:
            earned.add(code)
    return earned


def log_post(
    conn: sqlite3.Connection,
    user_id: int,
    *,
    platform: str,
    url: str,
    draft_id: int | None,
    tz_offset: int,
    now: datetime | None = None,
    language: str = "en-IN",
) -> dict:
    url = (url or "").strip()
    if url:
        parsed = urlparse(url)
        if parsed.scheme not in ("http", "https") or not parsed.netloc or len(url) > 500:
            raise ValueError("The post link must be a valid http(s) URL")

    source, quality = "manual", None
    if draft_id is not None:
        draft = conn.execute("SELECT * FROM drafts WHERE id = ? AND user_id = ?", (draft_id, user_id)).fetchone()
        if not draft:
            raise ValueError("Draft not found")
        if draft["logged"]:
            raise ValueError("You already logged this draft")
        source, language, quality = draft["source"], draft["language"], draft["quality"]
        platform = platform or draft["platform"]

    today = local_today(tz_offset, now)
    before = _stats_inputs(conn, user_id)
    counted_today = conn.execute(
        "SELECT COUNT(*) FROM posts WHERE user_id = ? AND local_date = ? AND counted = 1", (user_id, today)
    ).fetchone()[0]
    key = f"week:{week_key(today)}:%"
    week_awards = {r["key"] for r in conn.execute("SELECT key FROM awards WHERE user_id = ? AND key LIKE ?", (user_id, key))}

    award = compute_award(
        prior_dates=before["dates"], counted_today=counted_today, today=today,
        source=source, quality=quality, week_awards=week_awards,
    )
    try:
        conn.execute(
            "INSERT INTO posts (user_id, local_date, platform, url, draft_id, language, source, counted, points, breakdown) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (user_id, today, platform, url, draft_id, language, source, int(award["counted"]),
             award["points"], json.dumps(award["items"])),
        )
    except sqlite3.IntegrityError:
        raise ValueError("You already logged a post with that link") from None
    if draft_id is not None:
        conn.execute("UPDATE drafts SET logged = 1 WHERE id = ?", (draft_id,))
    for week_award in award["new_week_keys"]:
        conn.execute("INSERT OR IGNORE INTO awards (user_id, key) VALUES (?, ?)", (user_id, week_award))

    after = _stats_inputs(conn, user_id)
    owned = {r["key"][6:] for r in conn.execute("SELECT key FROM awards WHERE user_id = ? AND key LIKE 'badge:%'", (user_id,))}
    new_badges = sorted(_earned_badges(conn, user_id, after) - owned)
    for code in new_badges:
        conn.execute("INSERT OR IGNORE INTO awards (user_id, key) VALUES (?, ?)", (user_id, f"badge:{code}"))

    total = conn.execute("SELECT COALESCE(SUM(points), 0) FROM posts WHERE user_id = ?", (user_id,)).fetchone()[0]
    return {
        "counted": award["counted"],
        "points": award["points"],
        "items": award["items"],
        "streak": award["streak"],
        "total_points": total,
        "level": level_for(total),
        "new_badges": [{"code": c, "label": BADGES[c][0]} for c in new_badges],
    }


def progress(conn: sqlite3.Connection, user_id: int, tz_offset: int = 0) -> dict:
    today = local_today(tz_offset)
    data = _stats_inputs(conn, user_id)
    total = conn.execute("SELECT COALESCE(SUM(points), 0) FROM posts WHERE user_id = ?", (user_id,)).fetchone()[0]
    owned = {r["key"][6:] for r in conn.execute("SELECT key FROM awards WHERE user_id = ? AND key LIKE 'badge:%'", (user_id,))}
    counts = {
        r["local_date"]: r["n"]
        for r in conn.execute(
            "SELECT local_date, COUNT(*) n FROM posts WHERE user_id = ? AND counted = 1 GROUP BY local_date", (user_id,)
        )
    }
    today_date = date.fromisoformat(today)
    monday = today_date - timedelta(days=today_date.weekday())
    recent = [
        {
            "date": r["local_date"], "platform": r["platform"], "url": r["url"], "points": r["points"],
            "counted": bool(r["counted"]), "language": r["language"], "breakdown": json.loads(r["breakdown"]),
        }
        for r in conn.execute(
            "SELECT * FROM posts WHERE user_id = ? ORDER BY id DESC LIMIT 15", (user_id,)
        )
    ]
    return {
        "today": today,
        "total_points": total,
        "level": level_for(total),
        "posts": data["total"],
        "streak": current_streak(data["dates"], today),
        "best_streak": best_streak(data["dates"]),
        "posted_today": today in data["dates"],
        "week": [
            {"date": (monday + timedelta(days=i)).isoformat(), "posted": (monday + timedelta(days=i)).isoformat() in data["dates"]}
            for i in range(7)
        ],
        "week_days": week_days(data["dates"], today),
        "calendar": [
            {"date": (today_date - timedelta(days=i)).isoformat(), "count": counts.get((today_date - timedelta(days=i)).isoformat(), 0)}
            for i in range(34, -1, -1)
        ],
        "badges": [{"code": c, "label": l, "detail": d, "earned": c in owned} for c, (l, d) in BADGES.items()],
        "recent": recent,
        "rules": RULES,
    }


def leaderboard(conn: sqlite3.Connection, user_id: int, period: str) -> list[dict]:
    where, params = "", []
    if period == "week":
        today = datetime.now(timezone.utc).date()
        where = "WHERE p.local_date >= ?"
        params.append((today - timedelta(days=today.weekday())).isoformat())
    rows = conn.execute(
        f"SELECT u.id, u.username, SUM(p.points) pts, SUM(p.counted) posts FROM posts p "
        f"JOIN users u ON u.id = p.user_id {where} GROUP BY u.id HAVING pts > 0 ORDER BY pts DESC, posts DESC LIMIT 20",
        params,
    ).fetchall()
    return [
        {"rank": i + 1, "username": r["username"], "points": r["pts"], "posts": r["posts"], "you": r["id"] == user_id}
        for i, r in enumerate(rows)
    ]
