import sqlite3
from contextlib import closing
from dataclasses import replace
from pathlib import Path
import tempfile
import unittest

from opinion.archive import Archive
from opinion.classify import classify, Decision
from opinion.collect import CollectorBusy, writer_lock
from opinion.facilities import resolve_facilities
from opinion.local import LocalModel
from opinion.refresh_local import refresh_local
from opinion.source import Post


class RefreshLocalTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name) / "archive.sqlite3"
        self.store = Archive(self.path)
        self.store.init()
        self.facility = resolve_facilities("장애인콜택시")[0]
        self.model = LocalModel()
        self.post = Post("cafe", "career", "https://example.invalid/career", "장애인콜택시 기사 취업",
                         "장애인콜택시 근무를 추천하시나요? 교대 근무 시간이 궁금합니다.",
                         None, "unknown", "2026-11-25T12:00:00+09:00")
        self.old = Decision("related", "positive", None, ["장애인콜택시 근무를 추천하시나요"],
                            "추천을 긍정 표현으로 판정했습니다.", None, model_id="local/rules-v1",
                            prompt_version="rules-v1")
        self.store.save_decision("naver", self.facility, self.post, self.old)

    def rows(self):
        with self.store._read() as conn:
            return {(row["source"], row["facility_id"], row["url"]): dict(row)
                    for row in conn.execute("SELECT * FROM records")}

    def test_preview_and_apply_only_changed_v1_decisions(self):
        def post(key):
            return replace(self.post, source_id=key, url=f"https://example.invalid/{key}")

        unchanged = replace(post("unchanged"), title="장애인콜택시 이용 후기", snippet="배차가 신속해서 좋았다.")
        same = classify(self.facility, unchanged, self.model)
        self.store.save_decision("naver", self.facility, unchanged,
                                 replace(same, model_id="local/rules-v1", prompt_version="rules-v1"))
        self.store.save_decision("naver", self.facility, post("old-analyzer"), replace(self.old, model_id="archived/classifier"))
        self.store.save_decision("naver", self.facility, post("trained"), replace(self.old, model_id="local/tfidf-abc"))
        self.store.save_decision("naver", self.facility, post("failed"), replace(self.old, error="실패"))
        self.store.stage_new_posts("naver", self.facility, [post("pending")], publish_pending=True)
        self.store.save_decision("demo", self.facility, self.post, self.old)
        self.store.save_decision("naver", resolve_facilities("청계천")[0], self.post, self.old)
        before = self.rows()

        scoped = refresh_local(self.path, [self.facility], url=self.post.url)
        self.assertEqual((scoped["checked"], scoped["changed"], scoped["updated"]), (1, 1, 0))
        preview = refresh_local(self.path, [self.facility])
        self.assertEqual((preview["checked"], preview["changed"], preview["updated"]), (2, 1, 0))
        self.assertEqual(self.rows(), before)
        result = refresh_local(self.path, [self.facility], apply=True)
        self.assertEqual((result["changed"], result["updated"]), (1, 1))
        after = self.rows()
        key = ("naver", self.facility.id, self.post.url)
        corrected, original = after.pop(key), before.pop(key)
        # Unchanged verdicts keep their content and are attributed to the current rules.
        version = {"model_id", "prompt_version"}
        self.assertEqual({k: {f: v for f, v in row.items() if f not in version} for k, row in after.items()},
                         {k: {f: v for f, v in row.items() if f not in version} for k, row in before.items()})
        self.assertEqual(corrected["status"], "irrelevant")
        self.assertEqual(corrected["model_id"], self.model.model_id)
        mutable = {"model_id", "prompt_version", "status", "decision", "scope_sig"}
        self.assertEqual({k: v for k, v in corrected.items() if k not in mutable},
                         {k: v for k, v in original.items() if k not in mutable})
        self.assertEqual(refresh_local(self.path, [self.facility], apply=True)["updated"], 0)

    def test_collector_lock_and_storage_failure_preserve_all_original_rows(self):
        second = replace(self.post, source_id="second", url="https://example.invalid/second")
        self.store.save_decision("naver", self.facility, second, self.old)
        before = self.rows()
        with writer_lock(self.path):
            with self.assertRaises(CollectorBusy):
                refresh_local(self.path, [self.facility], apply=True)
        with self.store._write() as conn:
            conn.execute("""CREATE TRIGGER deny_refresh BEFORE UPDATE OF decision ON records
                          WHEN OLD.source_id='second' BEGIN SELECT RAISE(ABORT,'testing rollback'); END""")
        with self.assertRaises(sqlite3.IntegrityError):
            refresh_local(self.path, [self.facility], apply=True)
        self.assertEqual(self.rows(), before)

    def test_standalone_wal_backup_can_be_read_and_refreshed(self):
        copy = self.path.with_name("copy.sqlite3")
        with self.store._read() as source, closing(sqlite3.connect(copy)) as destination:
            source.backup(destination)
        self.assertFalse(Path(str(copy) + "-wal").exists())
        self.assertFalse(Path(str(copy) + "-shm").exists())
        self.assertEqual(refresh_local(copy, [self.facility])["updated"], 0)
        with Archive(copy)._read() as conn:
            self.assertEqual(conn.execute("SELECT status FROM records").fetchone()[0], "positive")
            with self.assertRaises(sqlite3.OperationalError):
                conn.execute("UPDATE records SET status='irrelevant'")
        self.assertEqual(refresh_local(copy, [self.facility], apply=True)["updated"], 1)
        with Archive(copy)._read() as conn:
            self.assertEqual(conn.execute("SELECT status FROM records").fetchone()[0], "irrelevant")
