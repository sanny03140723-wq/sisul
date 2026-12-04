import io
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock
from urllib.parse import parse_qs, urlsplit

from opinion.archive import Archive
from opinion.collect import run_collection, writer_lock
from fixtures import CHEONGGYECHEON, GOCHEOK, pinned
from opinion.facilities import resolve_facilities
from opinion.source import NaverSource


def article(number):
    return {
        "title": f"시설 이용 후기 {number}",
        "description": "산책로가 깨끗해서 좋았다",
        "link": f"https://news.example/naver/{number}",
        "originallink": f"https://press.example/articles/{number}",
    }


def positive(facility, post, feedback=None):
    return {
        "relevance": "related", "sentiment": "positive", "aspect": "청결",
        "evidence": [{"quote": post.snippet, "polarity": "positive"}],
        "reason": "시설 이용을 긍정적으로 평가했다.", "exclusion_reason": None,
    }


class IncrementalTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.db = Path(directory.name) / "archive.sqlite3"
        self.facilities = [pinned(*CHEONGGYECHEON)]
        self.items = [article(1), article(2)]
        self.page_size = 5
        self.source = NaverSource("sample", "sample", opener=self.open_page)
        self.model = Mock(model_id="local/rules-v2")
        self.model.predict.side_effect = positive

    def open_page(self, request, timeout):
        params = parse_qs(urlsplit(request.full_url).query)
        offset = int(params["start"][0]) - 1
        count = min(self.page_size, int(params["display"][0]))
        items = self.items[offset:offset + count]
        return io.BytesIO(json.dumps({"items": items, "total": len(self.items)}).encode())

    def collect(self, **options):
        with writer_lock(self.db):
            return run_collection(Archive(self.db), self.source, self.model, self.facilities,
                                  ["news"], workers=1, **options)

    def results(self):
        return Archive(self.db).query("naver")

    def test_completed_page_is_searchable_before_reading_the_next_page(self):
        self.page_size = 1

        def check_page(request, timeout):
            start = parse_qs(urlsplit(request.full_url).query)["start"][0]
            if start == "2":
                self.assertEqual(self.results()["counts"]["positive"], 1)
            return self.open_page(request, timeout)

        def check_model(facility, post, feedback=None):
            rows = self.results()["rows"]
            self.assertNotIn(post.url, [row["url"] for row in rows])
            return positive(facility, post, feedback)

        self.source.opener = check_page
        self.model.predict.side_effect = check_model
        self.collect()
        self.assertEqual(self.results()["counts"]["positive"], 2)

    def test_existing_article_skipped_across_runs_and_new_only_analyzed(self):
        self.source.observation_time = Mock(side_effect=[
            "2026-11-25T12:00:00+09:00", "2026-11-25T13:00:00+09:00", "2026-11-25T14:00:00+09:00",
        ])
        self.collect()
        original = {row["title"]: row for row in self.results()["rows"]}
        # The same news gateway link now points to a new publisher URL with another snippet.
        self.items[0].update(originallink="https://press.example/reissued/1", description="요약 변경")
        self.model.model_id = "local/tfidf-unit-test"
        self.model.predict.reset_mock()
        self.collect()
        self.model.predict.assert_not_called()
        self.items.insert(0, article(3))
        self.collect()
        self.assertEqual(self.model.predict.call_count, 1)
        self.assertEqual(self.model.predict.call_args.args[1].url, article(3)["originallink"])
        after = {row["title"]: row for row in self.results()["rows"]}
        self.assertEqual(len(after), 3)
        for title, row in original.items():
            self.assertEqual(after[title], row)

    def test_legacy_decisions_are_reclassified_from_saved_text_on_discovery_or_offline(self):
        self.items.append(article(3))
        self.collect()
        store = Archive(self.db)
        with store._write() as conn:
            conn.execute("UPDATE records SET model_id='previous-analyzer' WHERE source_id IN (?,?)",
                         (article(1)["link"], article(2)["link"]))
        # The first item no longer appears. The second now has a different snippet.
        self.items = [dict(article(2), description="바뀐 내용"), article(3)]
        self.model.predict.reset_mock()
        res = self.collect()
        self.assertEqual((res["stats"]["analyzed"], res["stats"]["cached"]), (1, 1))
        self.assertEqual(self.model.predict.call_args.args[1].snippet, article(2)["description"])
        self.assertEqual(self.collect(collect=False)["stats"]["analyzed"], 1)
        self.assertEqual(self.collect(collect=False)["stats"]["analyzed"], 0)
        self.assertEqual({row["model_id"] for row in self.results()["rows"]}, {self.model.model_id})

    def test_budget_backlog_survives_leaving_search_results(self):
        self.items.append(article(3))
        self.collect(max_analysis=1)
        self.items = []
        self.collect(max_analysis=1)
        self.collect(max_analysis=1)
        self.collect(max_analysis=1)
        self.assertEqual(self.results()["counts"]["positive"], 3)
        self.assertCountEqual([call.args[1].url for call in self.model.predict.call_args_list],
                              [article(i)["originallink"] for i in (1, 2, 3)])

    def test_combined_run_only_adopts_rediscovered_collect_only_records(self):
        self.collect(analyze=False)
        self.model.predict.assert_not_called()
        first_url = article(1)["originallink"]
        original = next(row for row in self.results()["rows"] if row["url"] == first_url)
        self.assertEqual(original["status"], "pending")

        self.items = [article(2), article(3)]
        self.collect()
        self.assertCountEqual([call.args[1].url for call in self.model.predict.call_args_list],
                              [article(i)["originallink"] for i in (2, 3)])
        self.model.predict.reset_mock()
        self.collect()
        self.model.predict.assert_not_called()
        self.assertEqual(next(row for row in self.results()["rows"] if row["url"] == first_url), original)

        self.collect(collect=False)
        self.model.predict.assert_called_once()
        self.assertEqual(self.model.predict.call_args.args[1].url, first_url)
        self.assertEqual(self.results()["counts"]["positive"], 3)

    def test_failure_retried_on_next_combined_run(self):
        self.items = [article(1)]
        self.model.predict.side_effect = ValueError("이번 실행에서 판정을 완료하지 못했습니다.")
        self.collect()
        self.assertEqual(self.model.predict.call_count, 1)
        self.items = []
        self.model.predict.side_effect = positive
        self.collect()
        self.collect()
        self.assertEqual(self.model.predict.call_count, 2)
        self.assertEqual(self.results()["counts"]["positive"], 1)

    def test_interrupt_before_a_verdict_can_resume_without_refetching_that_post(self):
        self.page_size = 1

        def interrupt_second(facility, post, feedback=None):
            if post.url == article(2)["originallink"]:
                raise KeyboardInterrupt
            return positive(facility, post, feedback)

        self.model.predict.side_effect = interrupt_second
        with self.assertRaises(KeyboardInterrupt):
            self.collect()
        self.assertEqual(self.results()["counts"]["positive"], 1)
        self.items = []
        self.model.predict.reset_mock()
        self.model.predict.side_effect = positive
        self.collect()
        self.model.predict.assert_called_once()
        self.assertEqual(self.model.predict.call_args.args[1].url, article(2)["originallink"])
        self.assertEqual(self.results()["counts"]["positive"], 2)

    def test_same_article_is_processed_once_per_facility_across_aliases(self):
        self.items = [article(1)]
        self.facilities.append(pinned(*GOCHEOK))
        self.collect()
        self.collect()
        self.assertCountEqual([call.args[0].id for call in self.model.predict.call_args_list],
                              [facility.id for facility in self.facilities])
        result = self.results()
        self.assertEqual((result["counts"]["positive"], result["documents"]), (2, 1))
