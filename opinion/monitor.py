"""Aggregates for the monitoring dashboard: period totals, trends, alerts, keywords and feeds.

Every figure is computed from the stored judgments. Periods use the publication date, so only
blog and news posts are dated; café posts carry no date and are reported separately.
"""
from __future__ import annotations

from collections import Counter
from datetime import date, datetime, timedelta
import json
import re

from .archive import Archive
from .confidence import tier as confidence_tier, trusted_sql
from .facilities import list_facilities
from .paths import archive_path
from .source import KST

DIVISIONS = [
    ("공단 전체", ["seoul-facilities"]),
    ("복지경제", ["underground-shops", "memorial-facilities", "accessible-taxi", "global-center"]),
    ("문화체육", ["world-cup-stadium", "jangchung-arena", "gocheok-dome", "cheonggyecheon", "childrens-grand-park"]),
    ("도로관리", ["olympic-daero", "dongbu-expressway", "gangbyeonbuk-ro", "seobu-expressway", "eonju-ro",
                 "bukbu-expressway", "naebu-ring", "gukhoe-daero", "yangjae-daero", "gyeongbu-seoul",
                 "umyeonsan-ro", "gangnam-ring", "expressway-service", "road-work-claims", "road-alliance"]),
    ("시설안전", ["construction-supervision", "utility-tunnel", "waterworks"]),
    ("교통사업", ["public-parking", "seoul-bike", "ddp-fashion-mall", "other-traffic"]),
]
OPINION = ("positive", "negative", "neutral", "mixed")
RELEVANT = ("positive", "negative", "neutral", "mixed", "held")
THIN_OPINIONS = 5          # fewer opinions than this: the index is not shown
ALERT_MIN, ALERT_RATIO = 5, 2.0
_STOP = set("""서울 서울시 서울시설공단 공단 시설 있는 있습니다 위한 위해 대한 통해 오늘 이번 지난 함께 진행 관련 경우 사진
이용 정보 가능 시간 운영 그리고 하는 했다 한다 있다 없는 이후 이날 오후 오전 밝혔다 말했다 기자 뉴스 지역 일대 부근 방향 구간
등을 등의 따르면 대해 이어 또한 한편 최근 올해 내년 지난해 오는 모든 가장 위해서 하고 하며 있어 있고 것으로 것이 것을 수도
때문 대한민국 우리 정말 너무 진짜 그냥 많이 다시 이번에 오늘은 어제 내일 바로 이렇게 그런 이런 저는 제가 저희 같은 같아요 하기 따라 장소 날씨 하는데 있는데 했는데 정도
의원 시의원 구의원 지적 문제 어려운 더불어민주당 민주당 국민의힘 위원회 위원 서울시의회 시의회 질의 요구 촉구 강조
열린 해서 사람 실제 사업 많아 근데 고척 상암 있다고 타고 보고 가기 타기 먼저 사실 생각보다 아주 좋지 그래도 정말로 있어서 있어요 있었어요 있었다 없어서 없어요 좋다 좋아요 좋아서 좋았다 좋았어요 좋습니다 좋은 좋고 좋네요 같다 같은데""".split())
_JOSA = re.compile(r"(?:으로|에서|에게|까지|부터|이나|이며|이고|와의|과의|에는|에도|은|는|이|가|을|를|에|의|로|와|과|도|만)$")


def _day(value):
    return date.fromisoformat(value)


def _name_filter(catalog):
    """Facility names written in any spacing, and the words they are made of ("장애인 콜택시")."""
    names = {n.replace(" ", "") for f in catalog.values() for n in (f.name, *f.aliases, *f.match_names, *f.queries)}
    parts = {w for f in catalog.values() for n in (f.name, *f.aliases, *f.match_names, *f.queries) for w in n.split()}
    long_names = [n for n in names if len(n) >= 3]

    def is_name(word):
        # "자전거" is part of 공공자전거 and "청계천변" contains 청계천; "주차" stays, it is a topic.
        return (word in names or word in parts or (len(word) >= 3 and any(word in n for n in names))
                or any(n in word for n in long_names))
    return is_name


def _tokens(text, is_name):
    """Content words of a judgment's quoted evidence, without facility names or particles."""
    words = set()
    for raw in re.findall(r"[가-힣]{2,8}", text):
        word = _JOSA.sub("", raw)
        if len(word) >= 2 and word not in _STOP and not is_name(word) and not is_name(raw):
            words.add(word)
    return words


def _index(pos, neg):
    return round(100 * (pos - neg) / (pos + neg)) if pos + neg >= THIN_OPINIONS else None


CHANNELS = ("news", "blog", "cafe")
MAX_SPAN = 92              # longest custom period, in days
CALENDAR_BACK = 365        # how far back the calendar offers dates


def _period(conn, meta, source, days, start=None, end=None):
    """The reporting period. Collection runs early in the morning, so the collection day holds only a
    few hours; the reference day is always the day before collection. A preset counts back `days`
    from the reference day; a custom range is kept inside the data and at most MAX_SPAN days."""
    latest = conn.execute(
        f"SELECT MAX(source_date) FROM records WHERE source=? AND status IN {RELEVANT} AND source_date<=?",
        (source, datetime.now(KST).date().isoformat())).fetchone()[0]
    if not latest:
        return None
    reference, partial = _day(latest), None
    if meta.get("last_collected_at"):
        collected = datetime.fromisoformat(meta["last_collected_at"]).astimezone(KST).date()
        partial, reference = collected.isoformat(), collected - timedelta(days=1)
    earliest = conn.execute(
        f"SELECT MIN(source_date) FROM records WHERE source=? AND status IN {RELEVANT} AND source_date>=?",
        (source, (reference - timedelta(days=CALENDAR_BACK)).isoformat())).fetchone()[0]
    earliest = _day(earliest) if earliest else reference
    if start or end:
        last = min(_day(end), reference) if end else reference
        first = min(_day(start), reference) if start else last
        if first > last:
            first, last = last, first
        first = max(first, last - timedelta(days=MAX_SPAN - 1))
        return first, last, reference, earliest, partial, True
    days = max(1, min(int(days), 60))
    return reference - timedelta(days=days - 1), reference, reference, earliest, partial, False


class _Row(dict):
    """A stored judgment row whose status may be lowered to 'held' when its rule is unreliable."""
    __getattr__ = dict.__getitem__


_READY = set()


def _ensure_schema(archive):
    """Create tables added after an archive was made (corrections), once per process."""
    if archive.path not in _READY and archive.path.is_file():
        archive.init()
        _READY.add(archive.path)


# Records joined with reviewer corrections: `status` is the corrected one when a reviewer set it.
_JOINED = """records r LEFT JOIN corrections c
    ON c.source=r.source AND c.facility_id=r.facility_id AND c.document_key=r.document_key"""
_STATUS = "COALESCE(c.status, r.status)"


def _trusted(channel, status, reason):
    """An opinion whose rule was right at least 40% of the time on this channel (config/confidence.json)."""
    return confidence_tier(channel, status, reason) in ("high", "medium")


# Statuses the confidence filter applies to. Praise has no rule above the bar yet (blog and news
# clause praise measured 25-36%), so filtering it would leave no positive at all; it stays as judged
# until its rules are improved and re-measured.
FILTERED = ("negative", "mixed")


def _confident_rows(rows, confident):
    """Rows with low-confidence complaints counted as held (보류) when `confident` is on."""
    out = []
    for r in rows:
        row = _Row(r)
        if (confident and row["status"] in FILTERED and not row["reviewed"]
                and not _trusted(row["channel"], row["status"], row["reason"])):
            row["status"] = "held"
        out.append(row)
    return out


def build(days=14, facility_id=None, source="naver", path=None, division=None, channel=None, start=None, end=None,
          confident=True):
    """Dashboard aggregates. The scope is one facility, one business division or everything; a
    channel narrows every figure except the channel comparison, which always shows all three.
    With `confident` (the default) complaints from rules measured below 40% precision count as held;
    surge alerts always use the confident counts."""
    catalog = {f.id: f for f in list_facilities()}
    divisions_by_name = dict(DIVISIONS)
    if division and division not in divisions_by_name:
        raise ValueError(division)
    if channel and channel not in CHANNELS:
        raise ValueError(channel)
    scope_ids = {facility_id} if facility_id else set(divisions_by_name[division]) if division else None
    in_scope = (lambda fid: True) if scope_ids is None else (lambda fid: fid in scope_ids)
    archive = Archive(archive_path(source, path))
    _ensure_schema(archive)
    with archive._read() as conn:
        meta = archive._metadata(conn, source)
        period = _period(conn, meta, source, days, start, end)
        if not period:
            return {"empty": True, **meta}
        start, end, reference, earliest, partial, custom = period
        days = (end - start).days + 1
        prev_start = start - timedelta(days=days)
        # A one-day view still shows the week around it.
        trend_start = min(start, end - timedelta(days=6))
        window = (source, (min(prev_start, trend_start) - timedelta(days=7)).isoformat(), end.isoformat())
        raw_rows = conn.execute(f"""
            SELECT r.facility_id, r.channel, r.source_date, {_STATUS} AS status, r.document_key,
                   c.status IS NOT NULL AS reviewed,
                   CASE WHEN r.status IN ('positive','negative','mixed') THEN json_extract(r.decision, '$.reason') END AS reason
            FROM {_JOINED}
            WHERE r.source=? AND r.source_date BETWEEN ? AND ? AND {_STATUS} IN {RELEVANT}""", window).fetchall()
        all_rows = _confident_rows(raw_rows, confident)
        rows = [r for r in all_rows if not channel or r["channel"] == channel]
        alert_rows = [r for r in (all_rows if confident else _confident_rows(raw_rows, True))
                      if not channel or r["channel"] == channel]
        cafe = {} if channel not in (None, "cafe") else dict(conn.execute(f"""
            SELECT facility_id, COUNT(*) FROM records INDEXED BY records_facility_summary
            WHERE source=? AND channel='cafe' AND status IN {OPINION} AND source_date IS NULL
            GROUP BY facility_id""", (source,)).fetchall())
        scope, args = "", [source, start.isoformat(), end.isoformat()]
        if scope_ids is not None:
            scope += f" AND r.facility_id IN ({','.join('?' * len(scope_ids))})"
            args += sorted(scope_ids)
        if channel:
            scope += " AND r.channel=?"
            args.append(channel)
        opinion_cols = f"""r.facility_id, r.facility_name, r.channel, r.source_date, r.title, r.snippet, r.url,
            {_STATUS} AS status, r.decision, r.document_key, c.status IS NOT NULL AS reviewed"""
        feed_rows = conn.execute(f"""
            SELECT {opinion_cols} FROM {_JOINED}
            WHERE r.source=? AND r.source_date BETWEEN ? AND ? AND {_STATUS} IN ('negative','positive','mixed') {scope}
            ORDER BY r.source_date DESC, r.observed_at DESC, r.url, r.facility_id LIMIT 400""", args).fetchall()
        text_rows = conn.execute(f"""
            SELECT {opinion_cols} FROM {_JOINED}
            WHERE r.source=? AND r.source_date BETWEEN ? AND ? AND {_STATUS} IN ('negative','positive','mixed') {scope}
            ORDER BY r.source_date DESC, r.observed_at DESC, r.url, r.facility_id""", args).fetchall()
    if confident:
        keep = lambda r: r["status"] not in FILTERED or r["reviewed"] or _trusted(
            r["channel"], r["status"], (json.loads(r["decision"]) if r["decision"] else {}).get("reason"))
        feed_rows = [r for r in feed_rows if keep(r)]
        text_rows = [r for r in text_rows if keep(r)]

    dates = [(trend_start + timedelta(days=i)).isoformat() for i in range((end - trend_start).days + 1)]
    in_period = lambda d: start.isoformat() <= d <= end.isoformat()
    in_prev = lambda d: prev_start.isoformat() <= d < start.isoformat()

    # Daily counts per facility and status.
    daily = Counter((r["facility_id"], r["source_date"], r["status"]) for r in rows)
    per_fac = {fid: Counter() for fid in catalog}
    prev_fac = {fid: Counter() for fid in catalog}
    trend = {d: Counter() for d in dates}
    channels = {ch: Counter() for ch in CHANNELS}
    for r in all_rows:
        # The channel comparison ignores the channel filter so the chosen channel stands among the others.
        if in_period(r["source_date"]) and in_scope(r["facility_id"]):
            channels[r["channel"]][r["status"]] += 1
    for r in rows:
        if r["source_date"] in trend and in_scope(r["facility_id"]):
            trend[r["source_date"]][r["status"]] += 1
        if in_period(r["source_date"]):
            per_fac[r["facility_id"]][r["status"]] += 1
        elif in_prev(r["source_date"]):
            prev_fac[r["facility_id"]][r["status"]] += 1

    # Negative surge: base-day negatives against the average of the seven days before, counted
    # only from rules that were right often enough, so a spike of weak judgments raises no alarm.
    daily_alert = Counter((r["facility_id"], r["source_date"], r["status"]) for r in alert_rows)
    alerts = []
    base = end.isoformat()
    history = [(end - timedelta(days=i)).isoformat() for i in range(1, 8)]
    for fid, fac in catalog.items():
        today = daily_alert[(fid, base, "negative")]
        avg7 = sum(daily_alert[(fid, d, "negative")] for d in history) / 7
        if today >= ALERT_MIN and today >= ALERT_RATIO * max(avg7, 0.5):
            alerts.append({"id": fid, "name": fac.name, "today": today, "avg7": round(avg7, 1),
                           "ratio": round(today / max(avg7, 0.5), 1)})
    alerted = {a["id"] for a in alerts}

    def summary(counter):
        pos, neg = counter["positive"], counter["negative"]
        return {"relevant": sum(counter[s] for s in RELEVANT), "positive": pos, "negative": neg,
                "neutral": counter["neutral"], "mixed": counter["mixed"], "index": _index(pos, neg)}

    divisions = []
    for name, ids in DIVISIONS:
        items = []
        for fid in ids:
            s = summary(per_fac[fid])
            s.update(id=fid, name=catalog[fid].name, cafe=cafe.get(fid, 0),
                     thin=s["positive"] + s["negative"] < THIN_OPINIONS, alert=fid in alerted,
                     prev=summary(prev_fac[fid]),
                     spark=[daily[(fid, d, "negative")] for d in dates])
            items.append(s)
        total = summary(sum((per_fac[i] for i in ids), Counter()))
        divisions.append({"name": name, "items": items, **total})

    selected = sum((c for f, c in per_fac.items() if in_scope(f)), Counter())
    previous = sum((c for f, c in prev_fac.items() if in_scope(f)), Counter())
    kpi = summary(selected)
    kpi["prev"] = summary(previous)
    kpi["alerts"] = len(alerts)

    # Keywords that appear in negative versus positive posts, counted once per document: an article
    # judged for three facilities is still one article.
    is_name = _name_filter(catalog)
    neg_words, pos_words = Counter(), Counter()
    posts, counted = [], set()
    for r in text_rows:
        decision = json.loads(r["decision"]) if r["decision"] else {}
        words = _tokens(" ".join(decision.get("evidence") or []), is_name)
        key = (r["document_key"], r["status"])
        if key not in counted:
            counted.add(key)
            # Sorted so equal counts keep one order on every run (and in the offline preview).
            if r["status"] == "negative":
                neg_words.update(sorted(words))
            elif r["status"] == "positive":
                pos_words.update(sorted(words))
        posts.append((r, decision, words))

    def item(r):
        decision = json.loads(r["decision"]) if r["decision"] else {}
        return {"facility": r["facility_name"], "facility_id": r["facility_id"], "channel": r["channel"],
                "date": r["source_date"], "title": r["title"], "snippet": r["snippet"][:180], "url": r["url"],
                "status": r["status"], "evidence": (decision.get("evidence") or [""])[0][:90],
                "reason": decision.get("reason", "")}

    # Issues confirmed from the whole post (flooding, council criticism, defects, complaints) come before
    # those inferred from a single clause's tone, which are less reliable in blog posts.
    strong = ("침수", "의회", "운영의 문제", "이용자가 겪은", "결함", "정체·병목")
    issues = [item(r) for r in feed_rows if r["status"] == "negative"]
    # News judgments were the most precise in evaluation; blog posts carry the most false alarms.
    rank = {"news": 0, "cafe": 1, "blog": 2}
    issues = sorted(issues, key=lambda p: (rank.get(p["channel"], 3), not any(k in p["reason"] for k in strong)))[:40]
    # Praise whose quoted evidence names the facility is the most clearly attributed; show it first.
    praise = [item(r) for r in feed_rows if r["status"] in ("positive", "mixed")]
    named = lambda p: any(n in p["evidence"] for n in (catalog[p["facility_id"]].name, *catalog[p["facility_id"]].aliases,
                                                        *catalog[p["facility_id"]].match_names))
    praise = sorted(praise, key=lambda p: not named(p))[:20]
    return {
        "empty": False, **meta, "source": source, "days": days, "start": start.isoformat(), "end": base,
        "confident": confident,
        "custom": custom, "reference": reference.isoformat(), "earliest": earliest.isoformat(), "max_span": MAX_SPAN,
        "partial_day": partial,
        "facility": {"id": facility_id, "name": catalog[facility_id].name} if facility_id else None,
        "division": division or next((n for n, ids in DIVISIONS if facility_id in ids), None) if facility_id or division else None,
        "channel": channel,
        "scope_ids": sorted(scope_ids) if scope_ids is not None else None,
        "kpi": kpi,
        "trend": [{"date": d, **summary(trend[d])} for d in dates],
        "channels": {k: summary(v) for k, v in channels.items()},
        "divisions": divisions, "alerts": sorted(alerts, key=lambda a: -a["ratio"]),
        "keywords": {"negative": neg_words.most_common(24), "positive": pos_words.most_common(24)},
        "network": _network(posts, catalog),
        "types": _types(posts),
        "heat": _heat(daily, catalog, start, end, scope_ids),
        "weekday": _weekday(rows, start, end, in_scope),
        "bump": _bump(posts, start, end),
        "timeline": _timeline(posts),
        "issues": issues, "praise": praise,
        "cafe_total": sum(n for f, n in cafe.items() if in_scope(f)),
        "rules": {"thin": THIN_OPINIONS, "alert_min": ALERT_MIN, "alert_ratio": ALERT_RATIO},
    }


def _network(posts, catalog, words=34, links=80):
    """Words that co-occur in the quoted evidence of opinion posts, linked to each other and to
    the facilities they were said about. A word's polarity is its count in negative posts."""
    df, neg, seen = Counter(), Counter(), {}
    for r, _, ws in posts:
        # One vote per document; a document negative for any facility counts as negative.
        seen.setdefault(r["document_key"], [set(), False])
        seen[r["document_key"]][0] |= ws
        seen[r["document_key"]][1] |= r["status"] == "negative"
    for ws, negative in seen.values():
        df.update(sorted(ws))
        if negative:
            neg.update(sorted(ws))
    top = [w for w, n in df.most_common(words) if n >= 2]
    keep = set(top)
    pairs, fac_links, fac_count = Counter(), Counter(), Counter()
    for ws, _ in seen.values():
        found = sorted(ws & keep)
        for i, a in enumerate(found):
            for b in found[i + 1:]:
                pairs[(a, b)] += 1
    for r, _, ws in posts:
        found = ws & keep
        for a in found:
            fac_links[(r["facility_id"], a)] += 1
        if found:
            fac_count[r["facility_id"]] += 1
    facilities = [f for f, _ in fac_count.most_common(8)]
    nodes = [{"id": w, "kind": "word", "n": df[w], "neg": neg[w]} for w in top]
    nodes += [{"id": "fac:" + f, "kind": "facility", "label": catalog[f].name, "n": fac_count[f]} for f in facilities]
    edges = [{"source": a, "target": b, "n": n} for (a, b), n in pairs.most_common(links) if n >= 2]
    for f in facilities:
        best = sorted(((n, w) for (fid, w), n in fac_links.items() if fid == f), reverse=True)[:4]
        edges += [{"source": "fac:" + f, "target": w, "n": n} for n, w in best if n >= 2]
    return {"nodes": nodes, "edges": edges}


_TYPE_RULES = [("침수", "침수·범람"), ("의회", "의회·감사 지적"), ("운영의 문제", "운영 문제 보도"),
               ("이용자가 겪은", "이용 불편"), ("결함", "시설 결함"), ("정체", "정체·병목")]


def issue_type(reason, aspect, channel):
    """What an opinion is about: the screening rule that decided an issue, or the clause's aspect."""
    reason = reason or ""
    kind = next((label for key, label in _TYPE_RULES if key in reason), None)
    return kind or aspect or ("이용 후기" if channel != "news" else "보도 속 평가")


def _types(posts):
    """Opinions per issue type, for negative and positive posts."""
    out = {"negative": Counter(), "positive": Counter()}
    for r, decision, _ in posts:
        if r["status"] not in out:
            continue
        out[r["status"]][issue_type(decision.get("reason"), decision.get("aspect"), r["channel"])] += 1
    return {k: v.most_common() for k, v in out.items()}


def _heat(daily, catalog, start, end, scope_ids, limit=14):
    """Opinions per facility and day across the period, busiest facilities first."""
    dates = [(start + timedelta(days=i)).isoformat() for i in range((end - start).days + 1)]
    ids = [f for f in catalog if scope_ids is None or f in scope_ids]
    volume = {f: sum(daily[(f, d, s)] for d in dates for s in ("positive", "negative")) for f in ids}
    ids = [f for f in sorted(ids, key=lambda f: -volume[f]) if volume[f]][:limit]
    return {"dates": dates,
            "rows": [{"id": f, "name": catalog[f].name,
                      "cells": [[daily[(f, d, "negative")], daily[(f, d, "positive")]] for d in dates]} for f in ids]}


def _weekday(rows, start, end, in_scope):
    """Related posts per weekday (Mon=0) and channel in the period, with the negative count."""
    out = {}
    for r in rows:
        d = r["source_date"]
        if not (start.isoformat() <= d <= end.isoformat()) or not in_scope(r["facility_id"]):
            continue
        cell = out.setdefault(r["channel"], [[0, 0] for _ in range(7)])[_day(d).weekday()]
        cell[0] += 1
        cell[1] += r["status"] == "negative"
    return out


def _bump(posts, start, end, words=8, buckets=6):
    """Rank of the leading negative words in consecutive slices of the period."""
    span = (end - start).days + 1
    # About five days per slice keeps enough negative posts in each one to rank words.
    k = min(buckets, max(3, span // 5))
    if span < 7:
        return {"buckets": [], "ranges": [], "words": []}
    edges = [start + timedelta(days=round(i * span / k)) for i in range(k + 1)]
    slices = [Counter() for _ in range(k)]
    total = Counter()
    for r, _, ws in posts:
        if r["status"] != "negative":
            continue
        day = _day(r["source_date"])
        i = next((j for j in range(k) if day < edges[j + 1]), k - 1)
        slices[i].update(sorted(ws))
        total.update(sorted(ws))
    lead = [w for w, _ in total.most_common(words)]
    labels, ranges = [], []
    for a, b in zip(edges, edges[1:]):
        last = b - timedelta(days=1)
        labels.append(f"{a.month}/{a.day}" if last <= a else f"{a.month}/{a.day}–{last.month}/{last.day}")
        ranges.append([a.isoformat(), max(a, last).isoformat()])
    ranks = []
    for c in slices:
        order = sorted(lead, key=lambda w: (-c[w], lead.index(w)))
        ranks.append({w: (order.index(w) + 1 if c[w] else None) for w in lead})
    return {"buckets": labels, "ranges": ranges, "words": [{"word": w, "total": total[w], "ranks": [r[w] for r in ranks],
                                          "counts": [c[w] for c in slices]} for w in lead]}


def _timeline(posts, limit=360):
    """Opinion posts for the time story: newest day first, news before cafés and blogs within a day."""
    rank = {"news": 2, "cafe": 1, "blog": 0}
    chosen = sorted(posts, key=lambda p: (p[0]["source_date"], rank.get(p[0]["channel"], 0)), reverse=True)[:limit]
    return [{"date": r["source_date"], "status": r["status"], "channel": r["channel"], "facility": r["facility_name"],
             "title": r["title"][:90], "url": r["url"], "evidence": (d.get("evidence") or [""])[0][:80]}
            for r, d, _ in chosen]


_WORDS, _IS_NAME = {}, []


def evidence_words(decision):
    """The dashboard's keywords of one stored judgment (its quoted evidence without names or particles)."""
    if decision not in _WORDS:
        if not _IS_NAME:
            _IS_NAME.append(_name_filter({f.id: f for f in list_facilities()}))
        if len(_WORDS) > 50000:
            _WORDS.clear()
        evidence = (json.loads(decision) if decision else {}).get("evidence") or []
        _WORDS[decision] = _tokens(" ".join(evidence), _IS_NAME[0])
    return _WORDS[decision]


def fold(text):
    """Text as the post search compares it: without spaces and in lower case."""
    return re.sub(r"\s+", "", text or "").lower()


def posts(days=14, facility_id=None, status=None, channel=None, page=1, size=30, source="naver", path=None,
          division=None, start=None, end=None, confident=False, q=None, by=None, weekday=None, kind=None):
    """Judged posts of the dashboard period, newest first; every opinion carries its confidence tier.
    With `confident`, complaints from rules measured below 40% precision are left out. `q` keeps posts
    whose title or summary contains the words (spaces ignored); with by="word" it keeps posts whose
    evidence has that keyword, exactly as the dashboard's keyword charts count it. `weekday` (Mon=0) one day of the week and
    `kind` one issue type of the dashboard's "무엇에 대한 의견인가"."""
    page, size = max(1, int(page)), max(10, min(int(size), 100))
    archive = Archive(archive_path(source, path))
    _ensure_schema(archive)
    with archive._read() as conn:
        conn.create_function("fold", 1, fold, deterministic=True)
        conn.create_function("issue_type", 3, issue_type, deterministic=True)
        meta = archive._metadata(conn, source)
        period = _period(conn, meta, source, days, start, end)
        if not period:
            return {"empty": True, "rows": [], "total": 0, "counts": {}, **meta}
        start, end = period[:2]
        days = (end - start).days + 1
        where = ["r.source=?", "r.source_date BETWEEN ? AND ?", f"{_STATUS} IN ('positive','negative','mixed','neutral')"]
        args = [source, start.isoformat(), end.isoformat()]
        if facility_id:
            where.append("r.facility_id=?")
            args.append(facility_id)
        elif division:
            ids = dict(DIVISIONS)[division]
            where.append(f"r.facility_id IN ({','.join('?' * len(ids))})")
            args += ids
        if channel:
            where.append("r.channel=?")
            args.append(channel)
        if fold(q) and by != "word":
            where.append("instr(fold(r.title || ' ' || r.snippet), ?) > 0")
            args.append(fold(q))
        if weekday is not None:
            where.append("(CAST(strftime('%w', r.source_date) AS INTEGER) + 6) % 7 = ?")
            args.append(int(weekday))
        if kind:
            where.append("issue_type(json_extract(r.decision, '$.reason'), json_extract(r.decision, '$.aspect'), r.channel) = ?")
            args.append(kind)
        if confident:
            condition, extra = trusted_sql(FILTERED)
            where.append(f"(c.status IS NOT NULL OR {condition})")
            args += extra
        base = " AND ".join(where)
        if by == "word" and (q or "").strip():
            # Keywords come from tokenizing the evidence, which SQL cannot do; pick the rows here.
            word = q.strip()
            ids = [rowid for rowid, decision in conn.execute(f"SELECT r.rowid, r.decision FROM {_JOINED} WHERE {base}", args)
                   if word in evidence_words(decision)]
            base += " AND r.rowid IN (SELECT value FROM json_each(?))"
            args.append(json.dumps(ids))
        counts = dict(conn.execute(f"SELECT {_STATUS}, COUNT(*) FROM {_JOINED} WHERE {base} GROUP BY 1", args).fetchall())
        if status:
            base += f" AND {_STATUS}=?"
            args.append(status)
        total = conn.execute(f"SELECT COUNT(*) FROM {_JOINED} WHERE {base}", args).fetchone()[0]
        found = conn.execute(f"""SELECT r.facility_id, r.facility_name, r.channel, r.source_date, r.title, r.snippet, r.url,
            {_STATUS} AS status, r.status AS judged, r.decision, r.document_key, c.status IS NOT NULL AS reviewed
            FROM {_JOINED} WHERE {base}
            ORDER BY r.source_date DESC, r.observed_at DESC, r.url, r.facility_id LIMIT ? OFFSET ?""",
                             (*args, size, (page - 1) * size)).fetchall()
    rows = []
    for r in found:
        decision = json.loads(r["decision"]) if r["decision"] else {}
        rows.append({"facility": r["facility_name"], "facility_id": r["facility_id"], "channel": r["channel"],
                     "date": r["source_date"], "title": r["title"], "snippet": r["snippet"][:220], "url": r["url"],
                     "status": r["status"], "evidence": (decision.get("evidence") or [""])[0][:120],
                     "reason": decision.get("reason", ""), "key": r["document_key"], "judged": r["judged"],
                     "reviewed": bool(r["reviewed"]),
                     "confidence": None if r["reviewed"] else confidence_tier(r["channel"], r["judged"], decision.get("reason"))})
    return {"empty": False, "start": start.isoformat(), "end": end.isoformat(), "days": days, "page": page,
            "size": size, "total": total, "counts": counts, "rows": rows, **meta}


def stamp(source="naver", path=None):
    """The last successful collection time, so an open dashboard can tell when to reload."""
    archive = Archive(archive_path(source, path))
    with archive._read() as conn:
        return {"last_collected_at": archive._metadata(conn, source).get("last_collected_at")}


CORRECTABLE = ("positive", "negative", "neutral", "mixed", "irrelevant")


def correct(facility_id, key, status, note=None, source="naver", path=None):
    """Record a reviewer's status for one judged post; None restores the rule's judgment."""
    if status is not None and status not in CORRECTABLE:
        raise ValueError(status)
    return Archive(archive_path(source, path)).correct(source, facility_id, key, status, note)

