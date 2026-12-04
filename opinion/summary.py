"""Aggregate a single facility search and retain the evidence behind each count."""
from __future__ import annotations

from collections import Counter
from dataclasses import dataclass
from datetime import datetime, timedelta
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

from .classify import classify

SENTIMENTS = ("positive", "negative", "neutral", "mixed")
STATUSES = (*SENTIMENTS, "irrelevant", "held", "failed")
CHANNELS = ("cafe", "blog", "news")


def canonical_url(url: str) -> str:
    """Ignore only well-known tracking keys. Preserve article, path and query identity."""
    if not url:
        return ""
    parsed = urlsplit(url.strip())
    args = [(k, v) for k, v in parse_qsl(parsed.query, keep_blank_values=True)
            if not k.lower().startswith("utm_") and k.lower() not in ("fbclid", "gclid")]
    return urlunsplit((parsed.scheme.lower(), parsed.netloc.lower(), parsed.path or "/", urlencode(args), ""))


@dataclass
class Summary:
    facility: dict
    source: str
    observed_at: str
    channels: list
    counts: dict
    by_channel: dict
    trend: list
    undated: int
    rows: list
    model: str
    positive_pct: float | None
    directional_positive_pct: float | None
    direction: str


def _unique_posts(posts):
    seen_urls, seen_ids = set(), set()
    for post in posts:
        url = canonical_url(post.url)
        source_key = (post.channel, post.source_id)
        duplicate = (url and url in seen_urls) or (post.source_id and source_key in seen_ids)
        if url:
            seen_urls.add(url)
        if post.source_id:
            seen_ids.add(source_key)
        if not duplicate:
            yield post


def _channel_state(record):
    return {key: getattr(record, key, default) for key, default in (
        ("channel", ""), ("status", "failed"), ("returned", 0),
        ("total", None), ("error", None), ("query_totals", {}))}


def _row(post, decision):
    if decision.error:
        status = "failed"
    elif decision.relevance == "irrelevant":
        status = "irrelevant"
    else:
        status = decision.sentiment or "held"
    return {
        "channel": post.channel, "title": post.title, "snippet": post.snippet, "url": post.url,
        "source_date": post.source_date, "date_kind": post.date_kind, "observed_at": post.observed_at,
        "status": status, "relevance": decision.relevance, "aspect": decision.aspect,
        "evidence": list(decision.evidence), "reason": decision.error or decision.reason,
        "exclusion_reason": decision.exclusion_reason, "model_id": decision.model_id,
        "prompt_version": decision.prompt_version, "latency_s": decision.latency_s,
    }


def summarize(facility, batch, model) -> Summary:
    rows = [_row(post, classify(facility, post, model)) for post in _unique_posts(batch.posts)]
    selected = list(dict.fromkeys([state.channel for state in batch.channels] + [r["channel"] for r in rows]))
    by_channel = {c: dict.fromkeys(STATUSES, 0) for c in selected}
    counts = dict.fromkeys(STATUSES, 0)
    end = datetime.fromisoformat(batch.observed_at).date()
    days = [(end - timedelta(days=n)).isoformat() for n in reversed(range(14))]
    daily = Counter()
    undated = 0
    for row in rows:
        channel, status = row["channel"], row["status"]
        by_channel[channel][status] += 1
        counts[status] += 1
        if not row["source_date"]:
            undated += 1
        elif status in ("positive", "negative"):
            daily[(row["source_date"], channel, status)] += 1
    # Cafés do not report publication dates. Emit lines for dated sources only.
    trend = [{"date": day, "channel": ch,
              "positive": daily[(day, ch, "positive")], "negative": daily[(day, ch, "negative")]}
             for day in days for ch in selected if ch in ("blog", "news")]
    completed = sum(counts[s] for s in SENTIMENTS)
    counts.update(completed=completed, unique=len(rows), fetched=len(batch.posts),
                  duplicates=len(batch.posts)-len(rows))
    pos, neg = counts["positive"], counts["negative"]
    direction = "none" if pos+neg == 0 else "tie" if pos == neg else "positive" if pos > neg else "negative"
    return Summary({"id": facility.id, "name": facility.name}, batch.source, batch.observed_at,
                   [_channel_state(s) for s in batch.channels], counts, by_channel, trend, undated, rows,
                   getattr(model, "model_id", type(model).__name__),
                   100*pos/completed if completed else None, 100*pos/(pos+neg) if pos+neg else None, direction)
