import json
import unittest
from copy import deepcopy
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

from opinion.classify import classify
from opinion.facilities import list_facilities
from opinion.local import LocalModel

DATA = Path(__file__).resolve().parents[1] / "data/demo_posts.json"
FAC = SimpleNamespace(id="cheonggyecheon", name="청계천", aliases=[], scope="산책로와 조명")
POST = SimpleNamespace(channel="blog", url="https://example.invalid/example", title="청계천 산책로", snippet="청계천 산책로는 깨끗했지만 조명이 어둡다.")
MIXED = {
    "relevance": "related", "sentiment": "mixed", "aspect": "산책로",
    "evidence": [{"quote": "산책로는 깨끗했지만", "polarity": "positive"},
                 {"quote": "조명이 어둡다", "polarity": "negative"}],
    "reason": "청결을 칭찬하고 어두운 조명을 지적한다.", "exclusion_reason": None,
}


class ClassificationTests(unittest.TestCase):
    def test_mixed_needs_exact_and_distinct_directional_quotes(self):
        output = classify(FAC, POST, Mock(predict=Mock(return_value=MIXED), model_id="fake"))
        self.assertEqual((output.sentiment, output.evidence, output.error),
                         ("mixed", ["산책로는 깨끗했지만", "조명이 어둡다"], None))
        for quote, polarity in (("청결해서 좋다", "negative"), ("조명이 어둡다", "positive"),
                                ("산책로는 깨끗했지만", "negative")):
            with self.subTest(quote=quote, polarity=polarity):
                data = deepcopy(MIXED)
                data["evidence"][1] = {"quote": quote, "polarity": polarity}
                model = Mock(predict=Mock(return_value=data), model_id="fake")
                failed = classify(FAC, POST, model)
                self.assertTrue(failed.error)
                self.assertIsNone(failed.sentiment)
                model.predict.assert_called_once_with(FAC, POST)

    def test_invalid_combinations_are_not_silently_counted(self):
        for patch in ({"sentiment": "positive"}, {"exclusion_reason": "other"},
                      {"relevance": "irrelevant"}, {"extra": "leak"}, {"evidence": []}):
            with self.subTest(patch=patch):
                result = classify(FAC, POST, Mock(predict=Mock(return_value={**MIXED, **patch}), model_id="fake"))
                self.assertTrue(result.error)

    def test_three_demo_facilities_include_edge_cases_and_valid_quotes(self):
        fixtures = json.loads(DATA.read_text(encoding="utf-8"))
        model = LocalModel()
        facilities = {f.id: f for f in list_facilities()}
        examples = {}
        for row in fixtures:
            for fid in row["facilities"]:
                post = SimpleNamespace(**row)
                decision = classify(facilities[fid], post, model)
                self.assertIsNone(decision.error, (row["title"], decision.error))
                examples[fid, row["snippet"]] = (decision.relevance, decision.sentiment)
        check = {
            "청계천 근처 카페 직원 채용": ("irrelevant", None),
            "청계천 산책로는 깨끗했지만 근처 식당 직원은 불친절해서 실망했다": ("related", "positive"),
            "청계천 산책로는 깨끗하고 쾌적해서 추천합니다": ("related", "positive"),
            "청계천 산책로 조명이 고장 나서 야간 이용이 불편하다": ("related", "negative"),
            "청계천 인근 식당 홀 직원 채용, 주 5일": ("irrelevant", None),
            "청계천 옆 식당 국물이 정말 맛있었다": ("irrelevant", None),
            "청계천 산책로 조명이 밝아져 밤에 걷기 편해졌다": ("related", "positive"),
            "청계천은 관리 인력이 부족해서 불편하다. 추가 채용이 필요하다": ("related", "negative"),
            "청계천 산책로 일부를 10일부터 통제한다": ("related", "neutral"),
            "청계천 풍경은 좋은데 산책로 악취는 심했다": ("related", "mixed"),
            "어제 청계천 이용해 봤는데…": ("related", None),
        }
        for text, expectation in check.items():
            self.assertEqual(examples["cheonggyecheon", text], expectation)
        multi = "청계천은 걷기 좋았는데 따릉이는 반납이 안 돼서 불편했다"
        self.assertEqual(examples["cheonggyecheon", multi], ("related", "positive"))
        self.assertEqual(examples["seoul-bike", multi], ("related", "negative"))
        self.assertEqual(examples["gocheok-dome", "고척돔에서 경기는 재밌었는데 좌석은 좁아 불편했다"], ("related", "negative"))
