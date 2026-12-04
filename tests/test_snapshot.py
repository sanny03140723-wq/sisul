"""The offline preview (dashboard/snapshot.js) must answer exactly like opinion/monitor.py."""
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import Mock
from urllib.parse import parse_qs

from fixtures import CHEONGGYECHEON, GOCHEOK, pinned
from opinion import monitor
from opinion.archive import Archive
from opinion.collect import run_collection
from opinion.local import LocalModel
from opinion.source import DemoSource

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import build_snapshot  # noqa: E402

NODE = shutil.which("node")


def python_answer(kind, query, source, db):
    q = {k: v[0] for k, v in parse_qs(query).items()}
    common = dict(source=source, path=db, start=q.get("start"), end=q.get("end"))
    if kind == "posts":
        return monitor.posts(int(q.get("days", 14)), q.get("facility"), q.get("status"), q.get("channel"),
                             int(q.get("page", 1)), division=q.get("division"), confident=q.get("confident") == "1",
                             q=q.get("q"), by=q.get("by"), kind=q.get("type"),
                             weekday=int(q["weekday"]) if "weekday" in q else None, **common)
    return monitor.build(int(q.get("days", 14)), q.get("facility"), division=q.get("division"), channel=q.get("channel"),
                         confident=q.get("confident", "1") != "0", **common)


def mismatches(db, source, queries):
    """(query, differing keys) for every query whose browser answer differs from the server's."""
    with tempfile.TemporaryDirectory() as tmp:
        data, asked = Path(tmp) / "data.json", Path(tmp) / "queries.json"
        data.write_text(json.dumps(build_snapshot.snapshot_data(db, source), ensure_ascii=False), encoding="utf-8")
        asked.write_text(json.dumps(queries), encoding="utf-8")
        out = subprocess.run([NODE, str(ROOT / "tests" / "snapshot_harness.cjs"), str(data), str(asked)],
                             capture_output=True, check=True).stdout
    browser = json.loads(out.decode("utf-8"))
    bad = []
    for (kind, query), got in zip(queries, browser):
        want = json.loads(json.dumps(python_answer(kind, query, source, db), ensure_ascii=False))
        keys = sorted(k for k in set(want) | set(got) if want.get(k) != got.get(k))
        if keys:
            bad.append((kind, query, keys))
    return bad


QUERIES = [["monitor", q] for q in (
    "days=14", "days=1", "days=7", "days=30", "days=30&confident=0", "days=14&channel=blog", "days=7&channel=news",
    "days=14&division=문화체육", "days=30&facility=cheonggyecheon", "days=14&facility=gocheok-dome&channel=blog",
    "start=2026-11-03&end=2026-11-21", "start=2999-01-01&end=2999-01-05")] + [["posts", q] for q in (
    "days=14", "days=30&status=negative", "days=30&status=neutral&page=2", "days=14&confident=1",
    "days=30&division=문화체육&channel=blog", "days=7&facility=cheonggyecheon&status=positive",
    "days=30&q=청계천&status=", "days=30&q=%20청계%20천%20&status=", "days=30&q=ABC&status=", "days=30&weekday=2&status=",
    "days=30&weekday=6&channel=blog&status=", "days=30&type=이용%20후기&status=", "days=30&type=보도%20속%20평가&status=",
    "days=30&by=word&q=없는단어&status=")]


def drill_queries(db):
    """Post-list queries the dashboard's charts open: every keyword, issue type and keyword-rank slice."""
    d = monitor.build(30, source="demo", path=db)
    words = [w for w, _ in d["keywords"]["negative"][:4] + d["keywords"]["positive"][:4]]
    words += [n["id"] for n in d["network"]["nodes"] if n["kind"] == "word"][:4]
    out = [f"days=30&by=word&q={w}&status=" for w in words]
    out += [f"days=30&type={k}&status={st}" for st in ("negative", "positive") for k, _ in d["types"][st]]
    for w in d["bump"]["words"][:2]:
        out += [f"days=30&start={a}&end={b}&by=word&q={w['word']}&status=negative" for a, b in d["bump"]["ranges"]]
    return [["posts", q.replace(" ", "%20")] for q in out]


@unittest.skipUnless(NODE, "Node.js is needed to run the preview script")
class SnapshotParityTests(unittest.TestCase):
    def test_preview_answers_like_the_server(self):
        with tempfile.TemporaryDirectory() as tmp:
            db = Path(tmp) / "archive.sqlite3"
            source = DemoSource()
            source.observation_time = Mock(return_value="2026-11-30T01:00:00+09:00")
            run_collection(Archive(db), source, LocalModel(), [pinned(*CHEONGGYECHEON), pinned(*GOCHEOK)],
                           ["cafe", "blog", "news"])
            if monitor.build(14, source="demo", path=db).get("empty"):
                self.skipTest("demo posts carry no dates in this archive")
            self.assertEqual(mismatches(db, "demo", QUERIES + drill_queries(db)), [])

    def test_preview_pages_are_self_contained(self):
        with tempfile.TemporaryDirectory() as tmp:
            db = Path(tmp) / "archive.sqlite3"
            source = DemoSource()
            source.observation_time = Mock(return_value="2026-11-30T01:00:00+09:00")
            run_collection(Archive(db), source, LocalModel(), [pinned(*CHEONGGYECHEON)], ["cafe", "blog", "news"])
            if monitor.build(14, source="demo", path=db).get("empty"):
                self.skipTest("demo posts carry no dates in this archive")
            original = build_snapshot.snapshot_data
            build_snapshot.snapshot_data = lambda path=None: original(path, "demo")
            try:
                build_snapshot.build(Path(tmp) / "out", db)
            finally:
                build_snapshot.snapshot_data = original
            files = sorted(p.name for p in (Path(tmp) / "out").iterdir())
            self.assertEqual(files, [build_snapshot.OUTPUT])      # one file, no sibling needed
            html = (Path(tmp) / "out" / build_snapshot.OUTPUT).read_text(encoding="utf-8")
            self.assertNotIn('src="/', html)
            self.assertNotIn('href="/monitor.css"', html)
            self.assertIn("OPINION_SNAPSHOT_DATA", html)
            self.assertIn("OPINION_PAGES", html)
