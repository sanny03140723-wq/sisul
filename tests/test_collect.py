import io
import json
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from urllib.error import HTTPError
from urllib.parse import parse_qs, urlsplit

from opinion.archive import Archive
from opinion.collect import CollectorBusy, main, run_collection, writer_lock
from opinion.facilities import resolve_facilities
from opinion.local import LocalModel
from fixtures import CHEONGGYECHEON, GOCHEOK, pinned
from opinion.source import DemoSource, NaverSource


def response(items, total=2000):
    return io.BytesIO(json.dumps({"items":items, "total":total}).encode())


class AnalyzerSelectionTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.db = Path(tmp.name) / "archive.sqlite3"
        for setting in (patch.dict("os.environ", {}, clear=True), patch("opinion.service.load_settings")):
            setting.start()
            self.addCleanup(setting.stop)

    def collect_cli(self, *args):
        out = io.StringIO()
        with redirect_stdout(out), redirect_stderr(io.StringIO()):
            code = main(["--db", str(self.db), "--facility", "청계천", "--channels", "blog", *args])
        self.assertEqual(code, 0)
        return json.loads(out.getvalue())["stats"]

    def test_default_naver_flow_saves_rule_evidence_and_skips_duplicates(self):
        article = {"title": "청계천 산책로 후기", "description": "청계천 산책로가 깨끗해서 좋았다.",
                   "link": "https://example.org/local-review"}
        source = NaverSource("example", "example", opener=lambda req, timeout: response([article], total=1))
        with patch("opinion.collect.NaverSource", return_value=source), \
                patch("opinion.collect.naver_configured", return_value=True):
            first = self.collect_cli()
            self.assertEqual((first["analyzer"], first["analyzed"], first["analysis_failures"]),
                             (LocalModel.model_id, 1, 0))
            row = Archive(self.db).query("naver")["rows"][0]
            self.assertEqual((row["status"], row["model_id"]), ("positive", first["analyzer"]))
            self.assertTrue(row["evidence"])
            for quote in row["evidence"]:
                self.assertTrue(quote in article["title"] or quote in article["description"])
            with patch.object(LocalModel, "predict", side_effect=AssertionError("duplicate analysis")):
                again = self.collect_cli()
            self.assertEqual((again["cached"], again["analyzed"]), (1, 0))

    def test_collect_only_then_rule_analysis_needs_no_naver_key(self):
        source = DemoSource()
        source.name = "naver"
        with patch("opinion.collect.NaverSource", return_value=source), \
                patch("opinion.collect.naver_configured", return_value=True):
            with patch.object(LocalModel, "__init__", side_effect=AssertionError("unexpected classification")):
                staged = self.collect_cli("--collect-only", "--max-per-query", "1")
            completed = self.collect_cli("--analyze-only")
        self.assertIsNone(staged["analyzer"])
        self.assertEqual((completed["analyzer"], completed["analyzed"], completed["analysis_failures"]),
                         (LocalModel.model_id, 1, 0))

    def test_demo_classifies_actual_text_and_reuses_saved_judgments(self):
        first = self.collect_cli("--source", "demo")
        self.assertEqual(first["analyzer"], LocalModel.model_id)
        self.assertGreater(first["analyzed"], 0)
        repeat = self.collect_cli("--source", "demo")
        self.assertEqual(repeat["analyzed"], 0)


class PagedCollectionTests(unittest.TestCase):
    def test_every_alias_paginates_to_its_own_cap(self):
        reqs = []
        def open_page(req, timeout):
            params = parse_qs(urlsplit(req.full_url).query)
            query = params["query"][0]
            start, size = int(params["start"][0]), int(params["display"][0])
            reqs.append((query, start, size))
            return response([{"title":"기사", "link":f"https://example.org/{i}"} for i in range(start, start+size)])
        facility = pinned(*GOCHEOK)
        src = NaverSource("id", "key", opener=open_page)
        pages = list(src.pages(facility,"blog",203,"2026-11-25"))
        self.assertEqual(sum(len(items) for items, _ in pages),406)
        for query in facility.queries:
            self.assertEqual([(st,n) for q,st,n in reqs if q==query],[(1,100),(101,100),(201,3)])

    def test_channel_auth_failure_skips_alias_retries_but_other_channel_continues(self):
        calls = []
        def opener(req, timeout):
            channel = urlsplit(req.full_url).path.rsplit("/",1)[1]
            calls.append(channel)
            if channel == "news":
                raise HTTPError("ignored", 401, "auth", {}, None)
            return response([], total=0)
        source = NaverSource("id","secret",opener=opener)
        facility = pinned(*GOCHEOK)
        failures = list(source.pages(facility,"news",10,"2026-11-25"))
        self.assertTrue(all(st.status == "failed" for _,st in failures))
        self.assertEqual(len(failures),len(facility.queries))
        self.assertEqual(calls,["news"])
        self.assertTrue(all(st.status == "ok" for _,st in source.pages(facility,"blog",10,"2026-11-25")))

    def test_second_page_failure_retains_first_page(self):
        calls = []
        def opener(req, timeout):
            calls.append(True)
            if len(calls)>1:
                raise HTTPError("ignored",403,"denied",{},None)
            return response([{"title":"게시글","link":f"https://example.org/{i}"} for i in range(100)])
        source = NaverSource("id","key",opener=opener)
        pages = list(source.pages(pinned(*CHEONGGYECHEON),"cafe",1000,"2026-11-25"))
        self.assertEqual([len(items) for items,state in pages],[100,0])
        self.assertEqual(pages[1][1].status,"failed")

    def test_api_cap_exact_and_early_empty_page(self):
        facility = pinned(*CHEONGGYECHEON)
        calls = []
        def accept(req, timeout):
            params=parse_qs(urlsplit(req.full_url).query)
            start, size=int(params["start"][0]),int(params["display"][0])
            calls.append((start,size))
            return response([{"title":"검색 결과","link":f"https://example.org/{i}"} for i in range(start,start+size)])
        source=NaverSource("id","key",opener=accept)
        self.assertEqual(sum(len(posts) for posts,_ in source.pages(facility,"news",1000,"2026-11-25")),1000)
        self.assertEqual(calls[-1],(901,100))
        empty=NaverSource("id","key",opener=lambda *args,**kwargs:response([]))
        self.assertEqual(len(list(empty.pages(facility,"news",1000,"2026-11-25"))),1)


class JobTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.path=Path(self.temp.name)/"archive.sqlite3"
        self.store=Archive(self.path)
        self.facility=pinned(*CHEONGGYECHEON)
        self.source=DemoSource()
        self.model=LocalModel()

    def job(self, **kwargs):
        return run_collection(self.store, self.source, self.model, [self.facility], ["cafe","blog","news"],
                              workers=1, **kwargs)

    def test_combined_default_analyzes_all_new_pairs_across_facilities(self):
        facilities = [pinned(*GOCHEOK), self.facility]
        args = (self.store, self.source, self.model, facilities, ["cafe", "blog", "news"])
        with patch.object(self.source, "pages", wraps=self.source.pages) as pages:
            initial = run_collection(*args)["stats"]
        self.assertEqual({call.args[2] for call in pages.call_args_list}, {5})
        self.assertGreater(initial["new_pairs"], 10)
        self.assertEqual(initial["analyzed"], initial["new_pairs"])
        self.assertFalse(initial["analysis_limit_reached"])
        with patch.object(self.model, "predict", side_effect=AssertionError("duplicate analysis")):
            self.assertEqual(run_collection(*args)["stats"]["analyzed"], 0)

    def test_explicit_analysis_limit_and_smaller_resume_across_facilities(self):
        facilities = [pinned(*GOCHEOK), self.facility]
        args = (self.store, self.source, self.model, facilities, ["cafe", "blog", "news"])
        with patch.object(self.source, "pages", wraps=self.source.pages) as pages:
            initial = run_collection(*args, max_analysis=10, workers=3)["stats"]
        self.assertEqual({c.args[2] for c in pages.call_args_list}, {5})
        self.assertEqual(initial["analyzed"], 10)
        self.assertTrue(initial["analysis_limit_reached"])
        self.assertGreater(initial["observed_pairs"], 13)
        with patch.object(self.source, "pages", side_effect=AssertionError("unexpected collection")):
            next_run = run_collection(*args, collect=False, max_analysis=3, workers=8)["stats"]
            last = run_collection(*args, collect=False, max_analysis=100)["stats"]
        self.assertEqual(next_run["analyzed"], 3)
        self.assertEqual(last["analyzed"], initial["observed_pairs"] - 13)
        self.assertFalse(last["analysis_limit_reached"])

    def test_invalid_analysis_limit_does_not_start_collection(self):
        with self.assertRaises(ValueError):
            self.job(max_analysis=0)
        self.assertFalse(self.path.exists())

    def test_collect_then_analyze_without_refetch_and_idempotent_repeat(self):
        with patch.object(self.model,"predict", wraps=self.model.predict) as predict:
            collected=self.job(analyze=False)
            self.assertEqual(collected["stats"]["analyzed"],0)
            self.assertFalse(predict.called)
            with patch.object(self.source,"pages", side_effect=AssertionError("network")):
                analyzed=self.job(collect=False, max_analysis=100)
            self.assertGreater(analyzed["stats"]["analyzed"],0)
            predict.reset_mock()
            repeat=self.job()
            predict.assert_not_called()
            self.assertEqual(repeat["stats"]["cached"],analyzed["stats"]["analyzed"])
            self.assertGreater(repeat["stats"]["repeated_results"],0)
            self.assertEqual(repeat["stats"]["analyzed"],0)

    def test_changed_snippet_for_known_id_keeps_the_first_judgment(self):
        items = json.loads(self.source.path.read_text(encoding="utf-8"))
        sample_file = self.path.parent / "sample.json"
        sample_file.write_text(json.dumps(items), encoding="utf-8")
        self.source = DemoSource(sample_file)
        initial = self.job(max_analysis=100)
        target = next(p for p in items if self.facility.id in p["facilities"]
                      and sum(p["url"] == other["url"] for other in items) == 1)
        target["title"] += " (수정)"
        sample_file.write_text(json.dumps([target]), encoding="utf-8")
        changed = self.job()
        self.assertEqual(changed["stats"]["analyzed"], 0)
        result = self.store.query("demo", facility_id=self.facility.id)
        self.assertEqual(result["total_rows"], initial["stats"]["observed_pairs"])
        self.assertFalse(any(r["title"].endswith("(수정)") for r in result["rows"]))

    def test_failed_classification_is_retried_without_new_collection(self):
        sample = self.job(analyze=False)
        with patch.object(self.model, "predict", side_effect=ValueError("예시 일시 오류")):
            failed = self.job(collect=False, max_analysis=100)
        self.assertEqual(failed["status"], "partial")
        self.assertEqual(failed["stats"]["analysis_failures"],sample["stats"]["observed_pairs"])
        recovered = self.job(collect=False, max_analysis=100)
        self.assertEqual(recovered["status"], "completed")
        self.assertEqual(recovered["stats"]["analyzed"],failed["stats"]["analysis_failures"])

    def test_pages_durable_after_interrupt_before_model(self):
        with patch.object(self.model, "predict", side_effect=KeyboardInterrupt), self.assertRaises(KeyboardInterrupt):
            self.job()
        with patch.object(self.source,"pages",side_effect=AssertionError("must not fetch")):
            resumed=self.job(collect=False)
        self.assertGreater(resumed["stats"]["analyzed"],0)

    def test_second_writer_rejected_then_lock_released(self):
        with writer_lock(self.path):
            with self.assertRaises(CollectorBusy):
                with writer_lock(self.path):
                    self.fail("writer must be exclusive")
        with writer_lock(self.path):
            self.assertTrue(self.path.parent.exists())

    def test_first_channel_results_are_judged_before_next_channel(self):
        order = []
        pages, predict = self.source.pages, self.model.predict
        def logged_pages(*args):
            order.append("collect")
            yield from pages(*args)
        def logged_predict(*args):
            order.append("analyze")
            return predict(*args)
        with patch.object(self.source, "pages", side_effect=logged_pages), patch.object(self.model,"predict",side_effect=logged_predict):
            self.job()
        self.assertEqual(order[:2], ["collect", "analyze"])
        self.assertEqual(order.count("collect"), 3)
