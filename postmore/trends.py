"""Gather what is being talked about online and rank it for one creator's interests.

Sources are free and keyless: Google News RSS (any topic), Hacker News (Algolia search)
and dev.to. Sarvam embeddings rank items by how close they are to the creator's field,
and near-duplicate headlines are merged so "covered by N sources" becomes a trend signal.
"""

import hashlib
import html
import math
import re
import threading
import time
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime

from . import sarvam

USER_AGENT = "Mozilla/5.0 (compatible; PostMoreOnline/0.2)"
CACHE_SECONDS = 600
MAX_INTERESTS = 4
DUPLICATE_SIMILARITY = 0.9

_cache: dict[str, tuple[float, object]] = {}
_cache_lock = threading.Lock()


def _cached(key: str, loader):
    now = time.time()
    with _cache_lock:
        hit = _cache.get(key)
        if hit and now - hit[0] < CACHE_SECONDS:
            return hit[1]
    value = loader()
    with _cache_lock:
        _cache[key] = (now, value)
        if len(_cache) > 300:
            for stale in sorted(_cache, key=lambda k: _cache[k][0])[:100]:
                del _cache[stale]
    return value


def _get(url: str) -> bytes:
    request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    with urllib.request.urlopen(request, timeout=7) as response:
        return response.read(2_000_000)


def _safe_url(url: str) -> str:
    return url if urllib.parse.urlparse(url).scheme in ("http", "https") else ""


def _item(title: str, url: str, source: str, *, published=None, engagement=None, comments=0, summary="") -> dict | None:
    title = html.unescape(re.sub(r"\s+", " ", title or "")).strip()
    url = _safe_url(url or "")
    if not title or not url:
        return None
    return {
        "id": hashlib.sha1(url.encode()).hexdigest()[:12],
        "title": title,
        "url": url,
        "source": source,
        "published": published,
        "engagement": engagement,
        "comments": comments,
        "summary": html.unescape(summary or "")[:240],
    }


def _google_news(query: str) -> list[dict]:
    url = (
        "https://news.google.com/rss/search?q="
        + urllib.parse.quote(f"{query} when:3d")
        + "&hl=en-IN&gl=IN&ceid=IN:en"
    )
    root = ET.fromstring(_get(url))
    items = []
    for node in root.iter("item"):
        title = node.findtext("title") or ""
        publisher = node.findtext("source") or "News"
        if title.endswith(f" - {publisher}"):
            title = title[: -len(publisher) - 3]
        published = None
        try:
            published = parsedate_to_datetime(node.findtext("pubDate")).astimezone(timezone.utc).isoformat()
        except (TypeError, ValueError):
            pass
        item = _item(title, node.findtext("link"), publisher, published=published)
        if item:
            items.append(item)
        if len(items) >= 10:
            break
    return items


def _hacker_news(query: str | None) -> list[dict]:
    since = int(time.time()) - 3 * 24 * 3600
    if query:
        params = {"query": query, "tags": "story", "numericFilters": f"created_at_i>{since}", "hitsPerPage": 10}
    else:
        params = {"tags": "front_page", "hitsPerPage": 12}
    url = "https://hn.algolia.com/api/v1/search?" + urllib.parse.urlencode(params)
    import json

    hits = json.loads(_get(url)).get("hits", [])
    items = []
    for hit in hits:
        link = hit.get("url") or f"https://news.ycombinator.com/item?id={hit.get('objectID')}"
        published = datetime.fromtimestamp(hit["created_at_i"], timezone.utc).isoformat() if hit.get("created_at_i") else None
        item = _item(
            hit.get("title"), link, "Hacker News",
            published=published, engagement=hit.get("points") or 0, comments=hit.get("num_comments") or 0,
        )
        if item:
            items.append(item)
    return items


def _dev_to(topic: str) -> list[dict]:
    tag = re.sub(r"[^a-z0-9]", "", topic.lower())
    if not tag:
        return []
    import json

    url = f"https://dev.to/api/articles?tag={tag}&top=7&per_page=8"
    items = []
    for article in json.loads(_get(url)):
        item = _item(
            article.get("title"), article.get("url"), "dev.to",
            published=article.get("published_at"),
            engagement=article.get("public_reactions_count") or 0,
            comments=article.get("comments_count") or 0,
            summary=article.get("description") or "",
        )
        if item:
            items.append(item)
    return items


def interests_for(profile: dict) -> list[str]:
    seen: dict[str, None] = {}
    candidates = [profile.get("field", "")] + re.split(r"[,;\n]", profile.get("interests", ""))
    for candidate in candidates:
        candidate = candidate.strip()
        if candidate and candidate.lower() not in {k.lower() for k in seen}:
            seen[candidate] = None
    return list(seen)[:MAX_INTERESTS]


def _gather(interests: list[str]) -> tuple[list[dict], dict[str, int]]:
    jobs = []
    for topic in interests:
        jobs.append(("Google News", topic, lambda t=topic: _google_news(t)))
        jobs.append(("Hacker News", topic, lambda t=topic: _hacker_news(t)))
        jobs.append(("dev.to", topic, lambda t=topic: _dev_to(t)))
    jobs.append(("Hacker News", "front page", lambda: _hacker_news(None)))

    def run(job):
        source, topic, loader = job
        try:
            return source, _cached(f"{source}:{topic.lower()}", loader)
        except Exception:
            return source, []  # one flaky feed must not take the radar down

    with ThreadPoolExecutor(max_workers=8) as pool:
        results = list(pool.map(run, jobs))
    items: list[dict] = []
    counts: dict[str, int] = {}
    for source, found in results:
        counts[source] = counts.get(source, 0) + len(found)
        items.extend(dict(entry) for entry in found)
    return items, counts


def _recency(published: str | None) -> float:
    if not published:
        return 0.4
    try:
        moment = datetime.fromisoformat(published.replace("Z", "+00:00"))
    except ValueError:
        return 0.4
    hours = max(0.0, (datetime.now(timezone.utc) - moment).total_seconds() / 3600)
    return math.exp(-hours / 48)


def _engagement_scores(items: list[dict]) -> dict[str, float]:
    """Percentile of engagement within each source, since points and reactions are not comparable."""
    scores: dict[str, float] = {}
    by_source: dict[str, list[dict]] = {}
    for item in items:
        by_source.setdefault(item["source"] if item["engagement"] is not None else "", []).append(item)
    for source, group in by_source.items():
        if not source:
            for item in group:
                scores[item["id"]] = 0.5
            continue
        ordered = sorted(group, key=lambda i: i["engagement"] + 2 * i["comments"])
        for rank, item in enumerate(ordered):
            scores[item["id"]] = rank / max(1, len(ordered) - 1)
    return scores


def _keyword_similarity(interests: list[str], item: dict) -> float:
    words = {w for topic in interests for w in re.findall(r"[a-z0-9]+", topic.lower()) if len(w) > 2}
    text = set(re.findall(r"[a-z0-9]+", f"{item['title']} {item['summary']}".lower()))
    return len(words & text) / max(1, len(words))


def build_radar(profile: dict, limit: int = 18) -> dict:
    """Return trending items ranked for this creator."""
    interests = interests_for(profile)
    if not interests:
        return {"interests": [], "items": [], "sources": {}}
    key = "radar:" + hashlib.sha1("|".join(interests).lower().encode()).hexdigest()
    return _cached(key, lambda: _rank(interests, limit))


def _rank(interests: list[str], limit: int) -> dict:
    items, counts = _gather(interests)
    unique: dict[str, dict] = {}
    for item in items:
        unique.setdefault(item["id"], item)
        # keep the version that carries engagement numbers
        if (item["engagement"] or 0) > (unique[item["id"]]["engagement"] or 0):
            unique[item["id"]] = item
    # "Trending" means recent: resubmitted old posts on a front page are not trends.
    items = [item for item in unique.values() if _recency(item["published"]) > math.exp(-10 * 24 / 48)]
    if not items:
        return {"interests": interests, "items": [], "sources": counts}

    texts = [f"{item['title']}. {item['summary']}".strip() for item in items]
    try:
        query = sarvam.embed(["; ".join(interests)], "task: search result | query: ")[0]
        vectors = sarvam.embed(texts, "title: none | text: ")
        relevance = [sarvam.dot(query, vector) for vector in vectors]
        method = "embeddings"
    except sarvam.SarvamError:
        relevance = [_keyword_similarity(interests, item) for item in items]
        vectors = None
        method = "keywords"
    low, high = min(relevance), max(relevance)
    spread = (high - low) or 1.0
    engagement = _engagement_scores(items)
    for item, rel in zip(items, relevance):
        fit = (rel - low) / spread
        item["fit"] = fit
        item["heat"] = 0.62 * fit + 0.18 * engagement[item["id"]] + 0.20 * _recency(item["published"])
    order = sorted(range(len(items)), key=lambda i: items[i]["heat"], reverse=True)

    # Merge near-duplicate headlines; how many outlets cover a story is itself a trend signal.
    kept: list[int] = []
    for index in order[:45]:
        match = None
        if vectors is not None:
            for other in kept:
                if sarvam.dot(vectors[index], vectors[other]) > DUPLICATE_SIMILARITY:
                    match = other
                    break
        if match is None:
            items[index]["covered_by"] = [items[index]["source"]]
            kept.append(index)
        else:
            covered = items[match]["covered_by"]
            if items[index]["source"] not in covered:
                covered.append(items[index]["source"])
    result = []
    for index in kept[:limit]:
        item = items[index]
        coverage = len(item["covered_by"])
        item["heat"] = round(min(1.0, item["heat"] + 0.06 * (coverage - 1)) * 100)
        item["fit"] = round(item["fit"] * 100)
        result.append(item)
    result.sort(key=lambda i: i["heat"], reverse=True)
    return {"interests": interests, "items": result, "sources": counts, "ranking": method}
