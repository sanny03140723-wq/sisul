import csv
import tempfile
import unittest
from pathlib import Path

from evaluation.score import LabelledPost, Observation, describe, load_labels, run


class EvaluationTests(unittest.TestCase):
    def test_retained_and_missed_use_different_denominators(self):
        pairs = [
            ("irrelevant", "neutral"), ("negative", "irrelevant"),
            ("negative", "failed"), ("negative", "negative"),
            ("held", "held"), ("positive", "positive"),
        ]
        rows = [Observation(gold, predicted, 1.0) for gold, predicted in pairs]
        result = describe(rows)
        self.assertEqual(result["irrelevant_in_retained"], {"count": 1, "of": 3, "percent": 33.33})
        self.assertEqual(result["negatives_discarded"]["of"], 3)
        self.assertEqual(result["negatives_discarded"]["count"], 1)
        self.assertEqual(result["negatives_missed"]["count"], 2)
        self.assertEqual(result["sentiment_agreement"]["percent"], 50)
        self.assertEqual(result["held"]["count"], 1)
        self.assertEqual(result["failure"]["count"], 1)
        self.assertEqual(result["seconds_per_100"], 100.0)

    def test_empty_and_all_failed_have_no_false_perfect_agreement(self):
        self.assertIsNone(describe([])["sentiment_agreement"]["percent"])
        result = describe([Observation("mixed", "failed", 0.25)])
        self.assertEqual(result["sentiment_agreement"]["percent"], 0)
        self.assertIsNone(result["irrelevant_in_retained"]["percent"])

    def test_explicit_mixed_datasets_and_unlabelled_rows_rejected(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "in.csv"
            fields = ["dataset", "facility_id", "channel", "url", "title", "snippet", "gold_status"]
            sample = ["live", "cheonggyecheon", "cafe", "https://example.org/1", "청계천", "불편", "negative"]
            for rows in ([sample, ["synthetic", *sample[1:]]], [[*sample[:-1], ""]], [sample, sample]):
                with path.open("w", newline="", encoding="utf-8") as stream:
                    writer = csv.writer(stream)
                    writer.writerow(fields)
                    writer.writerows(rows)
                with self.assertRaises(ValueError):
                    load_labels(path)

    def test_local_evaluates_offline_and_counts_abstentions(self):
        rows = [
            LabelledPost("synthetic", "cheonggyecheon", "cafe", "first", "청계천 산책로",
                         "청계천 산책로가 깨끗해서 좋았다.", "positive"),
            LabelledPost("synthetic", "cheonggyecheon", "blog", "second", "청계천",
                         "어제 청계천에 대해 쓰려고 했는데…", "held"),
        ]
        report = run(rows)["models"]["local"]
        self.assertEqual(report["overall"]["sample_size"], 2)
        self.assertEqual(report["overall"]["gold_by_prediction"]["positive"], {"positive": 1})
        self.assertEqual(report["by_channel"]["blog"]["held"]["count"], 1)
