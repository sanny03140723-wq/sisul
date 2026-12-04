"""Daily incremental collection: stop at previously collected posts, report capped queries, date cafés."""
from contextlib import closing
from datetime import date, timedelta
from io import BytesIO
import json
from pathlib import Path
import sqlite3
import tempfile
import unittest
from unittest.mock import Mock
from urllib.parse import parse_qs, urlsplit

from fixtures import CHEONGGYECHEON, pinned
from opinion.archive import Archive
from opinion.collect import run_collection
from opinion.local import LocalModel
from opinion.source import NaverSource

ENDPOINT = {"cafearticle": "cafe", "blog": "blog", "news": "news"}


def item(channel, n, day):
    row = {"title": f"청계천 산책로 기록 {n}", "description": f"청계천 산책로가 깨끗해서 좋았다 {n}",
           "link": f"https://example.test/{channel}/{n}"}
    if channel == "blog":
        row["postdate"] = day.strftime("%Y%m%d")
    if channel == "news":
        row["pubDate"] = f"{day.strftime('%a, %d %b %Y')} 03:00:00 +0900"
    return row


class DailyCollectionTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.db = Path(folder.name) / "archive.sqlite3"
        self.store = Archive(self.db)
        self.facility = pinned(*CHEONGGYECHEON)
        # Newest first, one post per day per channel, numbered so new posts get higher numbers.
        self.feed = {ch: [] for ch in ENDPOINT.values()}
        self.requests = []
        self.source = NaverSource("id", "secret", opener=self.serve, sleeper=lambda _: None)

    def publish(self, channel, numbers, newest, same_day=False):
        """Put posts at the head of a channel's results, newest first, dated back from `newest`."""
        posts = [item(channel, n, newest - timedelta(days=0 if same_day else i)) for i, n in enumerate(numbers)]
        self.feed[channel] = posts + self.feed[channel]

    def serve(self, request, timeout):
        url = urlsplit(request.full_url)
        channel = ENDPOINT[url.path.rsplit("/", 1)[1]]
        q = parse_qs(url.query)
        start, display = int(q["start"][0]), int(q["display"][0])
        self.requests.append((channel, start))
        rows = self.feed[channel]
        return BytesIO(json.dumps({"total": len(rows), "items": rows[start - 1:start - 1 + display]}).encode())

    def run_at(self, when, **kwargs):
        self.source.observation_time = Mock(return_value=when)
        self.requests.clear()
        return run_collection(self.store, self.source, LocalModel(), [self.facility], ["cafe", "blog", "news"],
                              incremental=True, max_per_query=kwargs.pop("cap", 300), **kwargs)

    def records(self, channel):
        with closing(sqlite3.connect(self.db)) as conn:
            return conn.execute("SELECT source_date, date_kind FROM records WHERE channel=? ORDER BY url",
                                (channel,)).fetchall()

    def test_second_run_stops_at_collected_posts_and_takes_only_new_ones(self):
        for ch in self.feed:
            self.publish(ch, range(400, 0, -1), date(2026, 11, 30))
        first = self.run_at("2026-12-01T01:00:00+09:00")
        self.assertEqual(first["stats"]["new_pairs"], 900)           # 300 per channel, the cap
        self.assertEqual(first["stats"]["capped_queries"], 3)        # nothing collected before: cap reached
        for ch in self.feed:
            self.publish(ch, range(450, 400, -1), date(2026, 12, 1))  # 50 new posts per channel
        second = self.run_at("2026-12-02T01:00:00+09:00")
        self.assertEqual(second["stats"]["new_pairs"], 150)
        self.assertEqual(second["stats"]["capped_queries"], 0)
        # First page: 50 new + 50 known → stop. One request per channel.
        self.assertEqual(sorted(self.requests), [("blog", 1), ("cafe", 1), ("news", 1)])

    def test_old_dated_page_stops_even_when_posts_are_unknown(self):
        self.publish("blog", range(10, 0, -1), date(2026, 11, 30))
        self.run_at("2026-12-01T01:00:00+09:00")
        # Unknown posts dated long before the previous collection (cutoff 11/30).
        self.feed["blog"] = [item("blog", 500 + n, date(2026, 10, 1) - timedelta(days=n)) for n in range(300)]
        self.run_at("2026-12-02T01:00:00+09:00")
        self.assertEqual([r for r in self.requests if r[0] == "blog"], [("blog", 1)])

    def test_cap_without_reaching_collected_posts_is_reported(self):
        for ch in self.feed:
            self.publish(ch, range(100, 0, -1), date(2026, 11, 30))
        self.run_at("2026-12-01T01:00:00+09:00")
        self.publish("news", range(1000, 600, -1), date(2026, 12, 1), same_day=True)  # 400 news posts in one day
        result = self.run_at("2026-12-02T01:00:00+09:00", cap=200)
        self.assertEqual(result["stats"]["capped_queries"], 1)
        self.assertTrue(any("한도 도달" in note for note in result["errors"]))

    def test_cafe_posts_first_seen_in_a_morning_run_take_the_previous_day(self):
        self.publish("cafe", range(5, 0, -1), date(2026, 11, 30))
        self.run_at("2026-12-01T01:00:00+09:00")
        self.assertTrue(all(d is None for d, _ in self.records("cafe")))  # no previous run: undated
        self.publish("cafe", range(8, 5, -1), date(2026, 12, 1))
        self.run_at("2026-12-02T01:10:00+09:00")
        dated = [r for r in self.records("cafe") if r[0]]
        self.assertEqual(dated, [("2026-12-01", "cafe_first_seen")] * 3)


if __name__ == "__main__":
    unittest.main()
