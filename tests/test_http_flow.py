"""Exercise the production HTTP handler using staged Naver results and a local analyzer."""
from email.message import Message
from pathlib import Path
import tempfile
from io import BytesIO
import json
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import patch
from urllib.error import HTTPError
from urllib.parse import urlsplit

from opinion.collect import run_collection
from opinion.archive import Archive
from opinion.facilities import resolve_facilities
from opinion.local import LocalModel
from opinion.server import DashboardHandler
from opinion.source import NaverSource


class FakeSocket:
    def __init__(self, request):
        self.request = request
        self.response = BytesIO()

    def makefile(self, mode, *args):
        return BytesIO(self.request)

    def sendall(self, value):
        self.response.write(value)


def request(path):
    sock = FakeSocket(f"GET {path} HTTP/1.1\r\nHost: localhost:8765\r\n\r\n".encode())
    DashboardHandler(sock, ("127.0.0.1", 1234), SimpleNamespace(server_port=8765))
    header, _, body = sock.response.getvalue().partition(b"\r\n\r\n")
    return int(header.split()[1]), header, body


def json_body(data):
    return BytesIO(json.dumps(data).encode())


class ProviderIntegrationTests(TestCase):
    def test_partial_search_preserves_news_and_directional_evidence(self):
        hits = []
        def naver_http(req, timeout):
            channel = urlsplit(req.full_url).path.rsplit("/", 1)[1]
            if channel == "blog":
                raise HTTPError(req.full_url, 403, "denied", Message(), None)
            row = {"title": "<b>청계천</b> 조명", "description": "시민 김모씨는 \"야간에 산책하기 편했다\"고 말했다",
                   "link": f"https://example.test/{channel}"}
            if channel == "news": row.update(originallink="https://press.test/article",pubDate="Wed, 25 Nov 2026 02:00:00 GMT")
            hits.append(channel)
            return json_body({"total":3,"items":[row]})
        with tempfile.TemporaryDirectory() as folder:
            db = Path(folder) / "archive.db"
            collected = run_collection(Archive(db), NaverSource("id", "secret", opener=naver_http),
                            LocalModel(), resolve_facilities("청계천"),
                            ["cafe","blog","news"], max_per_query=1)
            self.assertEqual(collected["status"],"partial")
            # Reading the archive never queries Naver or judges again.
            with patch("opinion.source.NaverSource._request", side_effect=AssertionError("queried Naver while reading")), \
                    patch.object(LocalModel, "predict", side_effect=AssertionError("reading reclassified saved posts")):
                result = Archive(db).query("naver", keyword="산책")
                negative = Archive(db).query("naver", keyword="산책", status="negative")
                self.assertEqual(negative["total_rows"],0)
        self.assertEqual(set(hits),{"cafearticle","news"})
        self.assertEqual([c["status"] for c in result["channels"]],["ok","failed","ok"])
        self.assertEqual(result["counts"]["positive"],2)
        self.assertEqual(result["undated"],1)
        news = next(row for row in result["rows"] if row["channel"]=="news")
        self.assertEqual(news["url"],"https://press.test/article")
        self.assertEqual(news["evidence"], ['시민 김모씨는 "야간에 산책하기 편했다"고 말했다'])
        self.assertEqual((news["relevance"], news["status"], news["aspect"], news["exclusion_reason"]),
                         ("related", "positive", "안전·조명", None))
        self.assertIn("긍정", news["reason"])

    def test_static_pages_and_removed_routes(self):
        status, header, _ = request("/")
        self.assertEqual(status, 302)
        self.assertIn(b"Location: /monitor", header)
        for path in ("/monitor", "/monitor/posts", "/monitor.js", "/monitor.css", "/posts.js", "/api/facilities?q=bogus"):
            self.assertEqual(request(path)[0], 200, path)
        for path in ("/ui.js", "/style.css", "/api/config"):
            self.assertEqual(request(path)[0], 404, path)

    def test_post_list_rejects_malformed_chart_conditions(self):
        for query in ("weekday=7", "weekday=12", "by=title", "q=" + "가" * 41, "type=" + "가" * 41):
            status, _, body = request("/api/monitor/posts?" + query)
            self.assertEqual(status, 400, query)
            self.assertIn("error", json.loads(body))
