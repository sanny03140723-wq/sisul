import io
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock
from urllib.error import HTTPError
from urllib.parse import parse_qs, urlsplit

from opinion.facilities import list_facilities, resolve_facilities
from fixtures import CHEONGGYECHEON, GOCHEOK, pinned
from opinion.source import DemoSource, NaverSource, search_posts


def response(*items, total=None):
    data = {"items": items, "total": len(items) if total is None else total}
    return io.BytesIO(json.dumps(data).encode())


def item(url="https://example.com/post", **changes):
    return {"title": "<b>청계천</b> &amp; 산책", "description": "조명이 밝다", "link": url, **changes}


def client(*results):
    return NaverSource("test-id", "test-secret", opener=Mock(side_effect=results), sleeper=lambda _: None)


class SourceTests(unittest.TestCase):
    def setUp(self):
        self.facility = pinned(*CHEONGGYECHEON)

    def test_catalog_and_aliases(self):
        self.assertEqual(len(list_facilities()), 32)
        for facility in list_facilities():
            self.assertTrue(facility.queries, facility.id)
            for query, channels in facility.query_channels:
                self.assertIn(query, facility.queries)
                self.assertTrue(channels and set(channels) <= {"cafe", "blog", "news"})
        self.assertEqual(resolve_facilities("고척돔"), resolve_facilities("고척 스카이돔"))
        self.assertEqual(resolve_facilities("따릉이")[0].id, "seoul-bike")
        self.assertGreater(len(resolve_facilities("도로")), 1)
        self.assertEqual(resolve_facilities("올림픽대로 정체"), [])
        self.assertEqual(resolve_facilities("등록밖"), [])
        self.assertEqual(resolve_facilities(" "), [])

    def test_three_channels(self):
        source = client(response(item(postdate="20260213")), response(item()),
                        response(item(originallink="https://outlet.test/original",
                                      pubDate="Fri, 13 Feb 2026 18:15:00 +0000"), total=101))
        batch = search_posts(self.facility, ("blog", "cafe", "news"), source)
        self.assertEqual(batch.source, "naver")
        self.assertEqual([p.source_date for p in batch.posts], ["2026-02-13", None, "2026-02-14"])
        self.assertEqual([p.date_kind for p in batch.posts], ["blog_posted", "unknown", "news_published"])
        self.assertEqual(batch.posts[2].url, "https://outlet.test/original")
        self.assertEqual(batch.posts[0].title, "청계천 & 산책")
        self.assertTrue(batch.observed_at.endswith("+09:00"))
        self.assertEqual(batch.channels[2].total, 101)
        for call, endpoint in zip(source.opener.call_args_list, ["blog", "cafearticle", "news"]):
            req = call.args[0]
            self.assertEqual(urlsplit(req.full_url).path, "/search/v1/" + endpoint)
            self.assertEqual(parse_qs(urlsplit(req.full_url).query)["sort"], ["date"])
            self.assertEqual(dict((k.lower(), v) for k, v in req.header_items())["x-ncp-apigw-api-key-id"], "test-id")

    def test_retries_429_then_succeeds(self):
        source = client(HTTPError("url", 429, "quota", {}, None), response(item()))
        batch = search_posts(self.facility, ("blog",), source)
        self.assertEqual(source.opener.call_count, 2)
        self.assertEqual(batch.channels[0].status, "ok")

    def test_channel_failure_and_empty_channel(self):
        source = client(HTTPError("url", 401, "auth", {}, None), response())
        result = search_posts(self.facility, ("news", "cafe"), source)
        self.assertEqual([(s.status, s.returned) for s in result.channels], [("failed", 0), ("ok", 0)])
        self.assertIn("401", result.channels[0].error)
        self.assertEqual(source.opener.call_count, 2)

    def test_malformed_response_and_non_web_link(self):
        source = client(io.BytesIO(b'{"total": 1}'), response(item("javascript:alert(1)")))
        batch = search_posts(self.facility, ("blog", "cafe"), source)
        self.assertEqual([s.status for s in batch.channels], ["failed", "failed"])
        self.assertEqual(batch.posts, [])

    def test_missing_date_is_unknown(self):
        batch = search_posts(self.facility, ("news", "blog"), client(response(item()), response(item(postdate="20260231"))))
        self.assertTrue(all(p.date_kind == "unknown" and p.source_date is None for p in batch.posts))

    def test_aliases_include_recent_articles_with_separate_totals(self):
        source = client(response(item("https://a.test/1", postdate="20260203"),
                                 item("https://a.test/2", postdate="20260202"), total=30),
                        response(item("https://a.test/3", postdate="20260204"), total=20))
        batch = search_posts(pinned(*GOCHEOK), ("blog",), source, limit=2)
        self.assertEqual([p.url for p in batch.posts], ["https://a.test/3", "https://a.test/1"])
        self.assertIsNone(batch.channels[0].total)
        self.assertEqual(batch.channels[0].query_totals, {"고척스카이돔": 30, "고척돔": 20})

    def test_duplicates_across_alias_queries_reach_summary(self):
        source = client(response(item()), response(item()))
        batch = search_posts(pinned(*GOCHEOK), ("cafe",), source)
        self.assertEqual(batch.channels[0].returned, 2)
        self.assertEqual(batch.posts[0].source_id, batch.posts[1].source_id)

    def test_retry_cap_and_missing_credentials(self):
        source = client(*(HTTPError("url", 503, "retry", {}, None) for _ in range(3)))
        batch = search_posts(self.facility, ("blog",), source)
        self.assertEqual(source.opener.call_count, 3)
        self.assertIn("503", batch.channels[0].error)
        missing = NaverSource("", "", opener=Mock(side_effect=AssertionError))
        empty = search_posts(self.facility, ("news",), missing)
        self.assertEqual(empty.channels[0].status, "failed")
        missing.opener.assert_not_called()

    def test_partial_query_failure_retains_verified_items(self):
        source = client(response(item()), HTTPError("url", 403, "auth", {}, None))
        batch = search_posts(pinned(*GOCHEOK), ("cafe",), source)
        self.assertEqual(batch.channels[0].status, "failed")
        self.assertEqual(batch.channels[0].returned, 1)
        self.assertEqual(len(batch.posts), 1)

    def test_demo_filters_targets_and_channels(self):
        rows = [dict(channel=ch, url="https://a.test/"+str(i), title="청계천", snippet="글",
                     source_date=None, facilities=[f]) for i,(f,ch) in enumerate(
                         [(self.facility.id, "cafe"), (self.facility.id, "news"), ("seoul-bike", "cafe")])]
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "posts.json"
            path.write_text(json.dumps(rows), encoding="utf-8")
            batch = search_posts(self.facility, ("cafe",), DemoSource(path))
        self.assertEqual(batch.source, "demo")
        self.assertEqual(len(batch.posts), 1)
        self.assertEqual(batch.channels[0].total, 1)
