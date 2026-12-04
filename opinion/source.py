"""Collect a capped, date-sorted sample of public search results for one facility."""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, datetime, timedelta, timezone
from email.utils import parsedate_to_datetime
from html import unescape
from http.client import HTTPException
import json
import os
from pathlib import Path
import re
import socket
from time import sleep
from typing import Iterator, Protocol
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode, urlsplit, urlunsplit
from urllib.request import Request, urlopen

from .facilities import Facility


ENDPOINTS = {"cafe": "cafearticle", "blog": "blog", "news": "news"}
API_BASE = "https://naverapihub.apigw.ntruss.com/search/v1"
KST = timezone(timedelta(hours=9))
DEMO_TIME = "2026-11-25T12:00:00+09:00"
DEMO_PATH = Path(__file__).resolve().parents[1] / "data" / "demo_posts.json"


@dataclass(frozen=True)
class Post:
    channel: str
    source_id: str
    url: str
    title: str
    snippet: str
    source_date: str | None
    date_kind: str
    observed_at: str


@dataclass
class ChannelState:
    channel: str
    status: str
    returned: int
    total: int | None
    error: str | None = None
    query_totals: dict[str, int] = field(default_factory=dict)
    # Queries that reached the result cap before meeting previously collected posts: possible gaps.
    capped: list[str] = field(default_factory=list)


@dataclass
class SearchBatch:
    posts: list[Post]
    channels: list[ChannelState]
    source: str
    observed_at: str


def _credentials() -> tuple[str, str]:
    for key, secret in (("NAVER_CLIENT_ID", "NAVER_CLIENT_SECRET"),
                        ("NCP_API_KEY_ID", "NCP_API_KEY"),
                        ("NAVER_API_KEY_ID", "NAVER_API_KEY")):
        values = (os.getenv(key, "").strip(), os.getenv(secret, "").strip())
        if all(values):
            return values
    return "", ""


def naver_configured() -> bool:
    return all(_credentials())


def _text(raw: object) -> str:
    if not isinstance(raw, str):
        return ""
    return " ".join(unescape(re.sub(r"<[^>]+>", "", raw)).split())


def _url(raw: object) -> str:
    if not isinstance(raw, str):
        return ""
    raw = unescape(raw.strip())
    if not raw or any(char.isspace() or ord(char) < 32 or char == "\\" for char in raw):
        return ""
    try:
        parts = urlsplit(raw)
        if parts.scheme not in ("http", "https") or not parts.hostname or parts.username is not None:
            return ""
        _ = parts.port  # validate malformed ports as well
        return urlunsplit((parts.scheme.lower(), parts.netloc.lower(), parts.path, parts.query, ""))
    except ValueError:
        return ""


def _date(channel: str, item: dict) -> tuple[str | None, str, str]:
    try:
        if channel == "blog":
            value = str(item.get("postdate", ""))
            if not re.fullmatch(r"\d{8}", value):
                return None, "unknown", ""
            day = datetime.strptime(value, "%Y%m%d").date().isoformat()
            return day, "blog_posted", day
        if channel == "news" and isinstance(item.get("pubDate"), str):
            time = parsedate_to_datetime(item["pubDate"])
            if time.tzinfo is not None:
                local = time.astimezone(KST)
                return local.date().isoformat(), "news_published", local.isoformat()
    except (TypeError, ValueError, OverflowError):
        pass
    return None, "unknown", ""


class SearchError(Exception):
    """A user-displayable problem and an optional batch-wide or channel-scoped stop."""

    def __init__(self, message, *, stop_scope=None):
        super().__init__(message)
        self.stop_scope = stop_scope


def _parse_item(channel: str, item: object, at: str) -> tuple[Post, str]:
    if not isinstance(item, dict):
        raise SearchError("결과 항목 형식 오류")
    link = _url(item.get("link"))
    original = _url(item.get("originallink")) if channel == "news" else ""
    url = original or link
    title, snippet = _text(item.get("title")), _text(item.get("description"))
    if not url or not (title or snippet):
        raise SearchError("웹 링크 또는 분석할 텍스트 누락")
    day, kind, sort_key = _date(channel, item)
    return Post(channel, link or url, url, title, snippet, day, kind, at), sort_key


class Source(Protocol):
    name: str

    def observation_time(self) -> str: ...

    def collect(self, facility: Facility, channel: str, limit: int, at: str) -> tuple[list[Post], ChannelState]: ...


class NaverSource:
    name = "naver"

    def __init__(self, client_id=None, client_secret=None, *, opener=urlopen, sleeper=sleep, queries=None):
        if client_id is None and client_secret is None:
            client_id, client_secret = _credentials()
        self.client_id = client_id
        self.client_secret = client_secret
        self.opener = opener
        self.sleeper = sleeper
        # Optional per-facility search terms for one run, e.g. narrower terms to reach older posts.
        self.queries = {key: tuple(value) for key, value in (queries or {}).items()}
        self._batch_error = None
        self._channel_errors = {}

    def observation_time(self) -> str:
        return datetime.now(KST).isoformat(timespec="seconds")

    def _request(self, channel: str, query: str, limit: int, start: int = 1) -> tuple[int, list]:
        if not (self.client_id and self.client_secret):
            raise SearchError("네이버 인증 키 미설정")
        params = urlencode({"query": query, "display": limit, "start": start, "sort": "date", "format": "json"})
        req = Request(f"{API_BASE}/{ENDPOINTS[channel]}?{params}", headers={
            "X-NCP-APIGW-API-KEY-ID": self.client_id,
            "X-NCP-APIGW-API-KEY": self.client_secret,
            "Accept": "application/json",
        })
        for attempt in range(3):
            try:
                with self.opener(req, timeout=12) as response:
                    data = json.load(response)
                if (not isinstance(data, dict) or not isinstance(data.get("items"), list)
                        or type(data.get("total")) is not int or data["total"] < 0):
                    raise SearchError("검색 응답 items/total 형식 오류")
                return data["total"], data["items"]
            except HTTPError as exc:
                if exc.fp is not None:
                    exc.close()
                if attempt == 2 or (exc.code != 429 and not 500 <= exc.code < 600):
                    raise SearchError(f"네이버 HTTP {exc.code}",
                                      stop_scope="channel" if exc.code in (401, 403) else None) from None
            except (URLError, HTTPException, TimeoutError, OSError) as exc:
                if isinstance(getattr(exc, "reason", exc), socket.gaierror):
                    raise SearchError("네이버 API HUB 서버 주소를 찾을 수 없습니다(DNS).", stop_scope="batch") from None
                if attempt == 2:
                    raise SearchError("네이버 연결 오류 또는 시간 초과") from None
            except (ValueError, UnicodeError):
                raise SearchError("검색 응답 JSON 형식 오류") from None
            self.sleeper(2 ** attempt)
        raise AssertionError("unreachable")

    def _query_pages(self, facility, channel, limit, at, *, paginate, stop=None):
        """Yield (query, total, entries, error, done) per page; `done` names why a query ended.

        `stop(posts)` is asked before the page is handed over, so it can compare the page with the
        archive before the caller stores it. A true answer ends the query at that page ("boundary")."""
        for query in dict.fromkeys(self.queries.get(facility.id, facility.queries)):
            allowed = facility.channels_for(query) if facility.id not in self.queries else None
            if allowed is not None and channel not in allowed:
                continue
            start = 1
            while start <= limit:
                if paginate and (self._batch_error or channel in self._channel_errors):
                    yield query, None, [], f"{query} · {self._batch_error or self._channel_errors[channel]}", "error"
                    break
                display = min(100, limit - start + 1)
                try:
                    total, items = self._request(channel, query, display, start)
                except SearchError as exc:
                    if paginate and exc.stop_scope == "batch":
                        self._batch_error = str(exc)
                    elif paginate and exc.stop_scope == "channel":
                        self._channel_errors[channel] = str(exc)
                    yield query, None, [], f"{query} · {exc}", "error"
                    break
                entries = []
                malformed = 0
                for rank, item in enumerate(items[:display], start-1):
                    try:
                        post, sort_key = _parse_item(channel, item, at)
                        entries.append((sort_key, rank, post))
                    except SearchError:
                        malformed += 1
                error = f"{query} · 링크 또는 텍스트가 잘못된 결과 {malformed}건" if malformed else None
                received = min(len(items), display)
                boundary = bool(stop and stop([post for _, _, post in entries]))
                if boundary:
                    done = "boundary"
                elif not paginate or not received or start + received > total:
                    done = "end"
                elif start + received > limit:
                    done = "cap"
                else:
                    done = None
                yield query, total, entries, error, done
                if done:
                    break
                start += received

    def pages(self, facility: Facility, channel: str, limit: int, at: str, stop=None) -> Iterator[tuple[list[Post], ChannelState]]:
        """Yield one page per query at a time, so a caller can durably stage it immediately.

        With `stop`, a query ends at the first page the callback recognises as already collected;
        a query that reaches `limit` without such a page is reported in `capped`."""
        if not 1 <= limit <= 1000:
            raise ValueError("검색어·채널당 상한은 1~1,000건입니다.")
        for query, total, entries, error, done in self._query_pages(facility, channel, limit, at, paginate=True, stop=stop):
            posts = [post for _, _, post in entries]
            totals = {query: total} if total is not None else {}
            capped = [query] if stop and done == "cap" else []
            yield posts, ChannelState(channel, "failed" if error else "ok", len(posts), total, error, totals, capped)

    def collect(self, facility: Facility, channel: str, limit: int, at: str) -> tuple[list[Post], ChannelState]:
        candidates, totals, errors = [], {}, []
        for query, total, entries, error, _ in self._query_pages(facility, channel, limit, at, paginate=False):
            candidates.extend(entries)
            if total is not None:
                totals[query] = total
            if error:
                errors.append(error)
        # Interleave queries on tied dates and undated café posts for the limited smoke-check sample.
        candidates.sort(key=lambda entry: entry[1])
        candidates.sort(key=lambda entry: entry[0], reverse=True)
        posts = [post for _, _, post in candidates[:limit]]
        total = next(iter(totals.values()), None) if len(facility.queries) == 1 else None
        return posts, ChannelState(channel, "failed" if errors else "ok", len(posts), total,
                                   " / ".join(errors) or None, totals)


class DemoSource:
    name = "demo"

    def __init__(self, path=DEMO_PATH):
        self.path = Path(path)

    def pages(self, facility, channel, limit, at, stop=None):
        yield self.collect(facility, channel, limit, at)

    def observation_time(self) -> str:
        return DEMO_TIME

    def collect(self, facility: Facility, channel: str, limit: int, at: str) -> tuple[list[Post], ChannelState]:
        data = json.loads(self.path.read_text(encoding="utf-8"))
        matching = [item for item in data if facility.id in item["facilities"] and item["channel"] == channel]
        posts = []
        for item in matching:
            day = item.get("source_date") if channel != "cafe" else None
            if day:
                day = date.fromisoformat(day).isoformat()
            kind = ("blog_posted" if channel == "blog" else "news_published") if day else "unknown"
            url = _url(item["url"])
            posts.append(Post(channel, item.get("source_id") or url, url, item["title"], item["snippet"], day, kind, at))
        posts.sort(key=lambda post: post.source_date or "", reverse=True)
        return posts[:limit], ChannelState(channel, "ok", min(limit, len(posts)), len(posts))


def search_posts(facility: Facility, channels: tuple[str, ...], source: Source, limit: int = 100) -> SearchBatch:
    if type(limit) is not int or not 1 <= limit <= 100:
        raise ValueError("채널당 표본 상한은 1~100입니다.")
    if any(channel not in ENDPOINTS for channel in channels):
        raise ValueError("지원하지 않는 검색 채널입니다.")
    at = source.observation_time()
    batch = SearchBatch([], [], source.name, at)
    for channel in dict.fromkeys(channels):
        posts, state = source.collect(facility, channel, limit, at)
        batch.posts.extend(posts)
        batch.channels.append(state)
    return batch
