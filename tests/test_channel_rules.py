"""Channel-specific judgment rules measured on the live blog, café and news label sets."""
import unittest

from opinion.classify import classify
from opinion.facilities import list_facilities
from opinion.local import LocalModel
from opinion.source import Post


class ChannelRulesTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.facilities = {facility.id: facility for facility in list_facilities()}
        cls.model = LocalModel()

    def judge(self, channel, facility, title, snippet):
        post = Post(channel, "post", "https://example.invalid/post", title, snippet, None, "unknown", "")
        decision = classify(self.facilities[facility], post, self.model)
        self.assertTrue(all(quote in title or quote in snippet for quote in decision.evidence))
        return decision.relevance, decision.sentiment

    def test_news_praise_needs_a_reported_verdict(self):
        self.assertNotEqual(self.judge("news", "cheonggyecheon", "청계천 원앙 보호활동",
                                       "중랑천·청계천 합류부 구간은 하폭이 넓고 여울이 발달했다")[1], "positive")
        self.assertEqual(self.judge("news", "gocheok-dome", "고척돔 방문",
                                    '그는 "어제 고척돔도 갔는데 굉장히 훌륭했다"고 말했다'), ("related", "positive"))

    def test_news_flood_precaution_is_not_damage(self):
        self.assertNotEqual(self.judge("news", "eonju-ro", "지하차도 침수 막아라",
                                       "구룡터널관리사무소에서 직원들이 터널 침수 상황에 대비하고 있다")[1], "negative")
        self.assertEqual(self.judge("news", "olympic-daero", "올림픽대로 침수",
                                    "올림픽대로 일부 구간이 물에 잠겨 차량이 고립됐다"), ("related", "negative"))

    def test_figurative_leak_in_sports_is_not_a_defect(self):
        self.assertNotEqual(self.judge("news", "gocheok-dome", "플레이오프 프리뷰",
                                       "고척돔 홈 경기를 앞두고 주전 이탈로 전력 누수가 크다")[1], "negative")

    def test_private_seobu_underground_road_is_out_of_scope(self):
        self.assertEqual(self.judge("news", "seobu-expressway", "침수로 통제되는 서부간선 지하도로",
                                    "서부간선도로 지하도로가 배수펌프 고장으로 침수돼 통제됐다")[0], "irrelevant")

    def test_cafe_reports_road_damage_next_to_the_road(self):
        snippet = "북부간선도로 포트홀에 쿵 하고 타이어 찢어졌어요"
        self.assertEqual(self.judge("cafe", "bukbu-expressway", "점심 먹고 맴찢", snippet), ("related", "negative"))

    def test_home_ads_praising_road_access_are_irrelevant(self):
        self.assertEqual(self.judge("cafe", "seobu-expressway", "[계약완료] 양평역 도보 2분 원룸",
                                    "서부간선도로 인접으로 교통 편리, 지하1층 편의점")[0], "irrelevant")


    # Cases from the 2026-11-30 collection (rules-v9).
    def test_only_the_tone_that_rates_the_facility_counts(self):
        self.assertNotEqual(self.judge("blog", "cheonggyecheon", "[서울 전시 추천] 광화문 전시",
                                       "고궁과 청계천 등을 즐길 수 있는 열린... 작품 설명도 잘 되어 있고 "
                                       "어두운 톤의 전시실과 조명이 참 잘 어울렸떤 것 같아요.")[1], "negative")
        self.assertNotEqual(self.judge("blog", "cheonggyecheon", "웨딩링 구매 후기",
                                       "먹고 나서는 청계천을 따라 걷다가 명동까지 갔다. "
                                       "어두워지고 길에 조명도 켜져 있어서 사진도 한 장 남겼다.")[1], "negative")
        self.assertNotEqual(self.judge("blog", "cheonggyecheon", "닭한마리 골목",
                                       "청계천 방향 좁은 거리로 이어지는데 사람들도 많고")[1], "negative")

    def test_an_alternative_is_not_the_subject(self):
        self.assertNotEqual(self.judge("news", "seoul-bike", "철도노조 준법투쟁 5일째 출근길",
                                       '따릉이(자전거)나 킥보드를 타야겠다" "4호선도 출근 시간에 배차간격이 '
                                       '13분이라니" 등으로 불편을 호소했다.')[1], "negative")

    def test_past_problem_now_solved(self):
        self.assertNotEqual(self.judge("blog", "cheonggyecheon", "청혈 한약차",
                                       "예전에 청계천에 더러운 물들이 지금은 고기가 사는 일급수로 바뀌어졌습니다.")[1],
                            "negative")

    def test_guide_recommendation_is_not_an_experience(self):
        self.assertNotEqual(self.judge("blog", "cheonggyecheon", "광화문 마켓 개막",
                                       "광화문에서 청계천까지 이어서 걷기 좋다 · 문의: 02-3788-8168")[1], "positive")
        self.assertEqual(self.judge("cafe", "cheonggyecheon", "징검다리 건너며 바라본 청계천",
                                    "징검다리 건너며 바라본 청계천, 언제 봐도 좋아요~ "
                                    "이 맛에 산책을 꾸준히 나오게 돼요!")[1], "positive")

    def test_negated_praise_is_negative(self):
        self.assertEqual(self.judge("blog", "gocheok-dome", "원래 인생은 hell이라",
                                    "들렀는데 고척돔 가야되는 친구가 있어서! 빨리할게요~ 막 이러셔서 거의 걸어다니는... "
                                    "다녀왔습니다 고척에서 공연을 보는건 처음이었는데 시야가 확실히 좋지는 않더라고요.. "
                                    "야구였으면 정말 시야가 좋은...")[1], "negative")


if __name__ == "__main__":
    unittest.main()
