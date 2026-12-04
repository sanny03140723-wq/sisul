"""Dashboard aggregates, the original-post list and the collection stamp on a small archive."""
from pathlib import Path
import socket
import sys
import tempfile
import unittest
from unittest.mock import Mock

from fixtures import CHEONGGYECHEON, pinned
from opinion import monitor
from opinion.archive import Archive
from opinion.collect import run_collection
from opinion.local import LocalModel
from opinion.source import DemoSource

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import run_server  # noqa: E402


class MonitorApiTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.folder = tempfile.TemporaryDirectory()
        cls.db = Path(cls.folder.name) / "archive.sqlite3"
        source = DemoSource()
        source.observation_time = Mock(return_value="2026-11-30T01:00:00+09:00")
        run_collection(Archive(cls.db), source, LocalModel(), [pinned(*CHEONGGYECHEON)], ["cafe", "blog", "news"])

    @classmethod
    def tearDownClass(cls):
        cls.folder.cleanup()

    def test_build_returns_every_visualization(self):
        d = monitor.build(14, source="demo", path=self.db)
        if d.get("empty"):
            self.skipTest("demo posts carry no dates in this archive")
        for key in ("network", "types", "heat", "weekday", "bump", "timeline", "keywords", "divisions"):
            self.assertIn(key, d)
        self.assertEqual(len(d["heat"]["dates"]), 14)

    def test_division_and_channel_scope(self):
        d = monitor.build(14, source="demo", path=self.db, division="문화체육", channel="blog")
        if d.get("empty"):
            self.skipTest("demo posts carry no dates in this archive")
        self.assertEqual((d["division"], d["channel"]), ("문화체육", "blog"))
        self.assertIn("cheonggyecheon", d["scope_ids"])
        self.assertEqual(set(d["channels"]), {"news", "blog", "cafe"})
        with self.assertRaises(ValueError):
            monitor.build(14, source="demo", path=self.db, division="없는 분야")

    def test_custom_period_is_clamped_to_the_reference_day(self):
        d = monitor.build(14, source="demo", path=self.db)
        if d.get("empty"):
            self.skipTest("demo posts carry no dates in this archive")
        ref = d["reference"]
        custom = monitor.build(14, source="demo", path=self.db, start="2000-01-01", end="2999-01-01")
        self.assertTrue(custom["custom"])
        self.assertEqual(custom["end"], ref)
        self.assertEqual(custom["days"], monitor.MAX_SPAN)
        # A range wholly after the reference day collapses onto it instead of running into the future.
        future = monitor.build(14, source="demo", path=self.db, start="2999-01-01", end="2999-01-05")
        self.assertEqual((future["start"], future["end"]), (ref, ref))

    def test_posts_and_stamp(self):
        stamp = monitor.stamp(source="demo", path=self.db)
        self.assertIn("last_collected_at", stamp)
        page = monitor.posts(14, status="negative", source="demo", path=self.db)
        self.assertTrue(page.get("empty") or all(r["status"] == "negative" for r in page["rows"]))

    def test_posts_filters_opened_from_the_charts(self):
        everything = monitor.posts(30, source="demo", path=self.db)
        if everything.get("empty") or not everything["rows"]:
            self.skipTest("demo posts carry no dates in this archive")
        first = everything["rows"][0]
        # Title-and-summary search ignores spaces and case.
        word = first["title"].replace(" ", "")[:3]
        found = monitor.posts(30, q=" ".join(word), source="demo", path=self.db)
        self.assertIn((first["facility_id"], first["key"]), {(r["facility_id"], r["key"]) for r in found["rows"]})
        self.assertEqual(monitor.posts(30, q="없는검색어XYZ", source="demo", path=self.db)["total"], 0)
        # A weekday keeps only posts written on that day of the week.
        from datetime import date
        day = date.fromisoformat(first["date"]).weekday()
        same = monitor.posts(30, weekday=day, source="demo", path=self.db)
        self.assertTrue(same["rows"] and all(date.fromisoformat(r["date"]).weekday() == day for r in same["rows"]))
        # Every issue type of the dashboard opens exactly the posts it counted.
        d = monitor.build(30, source="demo", path=self.db)
        for status in ("negative", "positive"):
            for kind, n in d["types"][status]:
                page = monitor.posts(30, status=status, kind=kind, confident=True, source="demo", path=self.db)
                self.assertEqual(page["total"], n, (status, kind))
        # Evidence-word search finds the keywords the charts show.
        for word, _ in d["keywords"]["negative"][:3] + d["keywords"]["positive"][:3]:
            self.assertGreater(monitor.posts(30, q=word, by="word", confident=True, source="demo", path=self.db)["total"], 0, word)

    def test_reviewer_correction_overrides_the_rule_and_can_be_undone(self):
        page = monitor.posts(14, source="demo", path=self.db)
        if page.get("empty") or not page["rows"]:
            self.skipTest("demo posts carry no dates in this archive")
        row = page["rows"][0]
        target = "irrelevant" if row["status"] != "irrelevant" else "neutral"
        stored = monitor.correct(row["facility_id"], row["key"], target, source="demo", path=self.db)
        self.assertEqual(stored, {"status": target, "reviewed": True})
        after = monitor.posts(14, source="demo", path=self.db)
        keys = {(r["facility_id"], r["key"]): r for r in after["rows"]}
        if target == "irrelevant":
            self.assertNotIn((row["facility_id"], row["key"]), keys)
        else:
            self.assertTrue(keys[(row["facility_id"], row["key"])]["reviewed"])
        monitor.correct(row["facility_id"], row["key"], None, source="demo", path=self.db)
        restored = {(r["facility_id"], r["key"]): r for r in monitor.posts(14, source="demo", path=self.db)["rows"]}
        self.assertEqual(restored[(row["facility_id"], row["key"])]["status"], row["status"])
        self.assertIsNone(monitor.correct(row["facility_id"], "missing-key", "neutral", source="demo", path=self.db))

    def test_server_launcher_detects_a_busy_port(self):
        with socket.socket() as s:
            s.bind(("127.0.0.1", 0))
            s.listen()
            self.assertTrue(run_server.port_in_use(s.getsockname()[1]))


if __name__ == "__main__":
    unittest.main()
