import unittest

from opinion.classify import classify
from opinion.facilities import list_facilities
from opinion.local import LocalModel
from opinion.source import Post


class LocalRulesTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.facilities = {facility.id: facility for facility in list_facilities()}
        cls.model = LocalModel()

    def judge(self, facility, title, snippet):
        post = Post("cafe", "post", "https://example.invalid/post", title, snippet, None, "unknown", "")
        decision = classify(self.facilities[facility], post, self.model)
        self.assertIsNone(decision.error)
        self.assertEqual(decision.model_id, self.model.model_id)
        self.assertTrue(decision.reason.strip())
        self.assertTrue(all(quote in title or quote in snippet for quote in decision.evidence))
        return decision

    def test_target_changes_the_sentiment_of_the_same_post(self):
        title = "주말 나들이 기록"
        snippet = "청계천 산책로는 쾌적했다. 따릉이 반납은 불편했다."
        for facility, expected, foreign in (("cheonggyecheon", "positive", "따릉이"),
                                            ("seoul-bike", "negative", "청계천")):
            with self.subTest(facility=facility):
                decision = self.judge(facility, title, snippet)
                self.assertEqual((decision.relevance, decision.sentiment), ("related", expected))
                self.assertTrue(decision.evidence)
                self.assertTrue(all(foreign not in quote for quote in decision.evidence))

    def test_positive_word_followed_by_negation(self):
        decision = self.judge("cheonggyecheon", "산책 후기", "청계천 산책로는 전혀 깨끗하지 않았다.")
        self.assertEqual(decision.sentiment, "negative")
        self.assertTrue(any("않" in quote for quote in decision.evidence))

    def test_nearby_cafe_opinion_is_not_attributed_to_the_facility(self):
        decision = self.judge("cheonggyecheon", "퇴근길에 들른 청계천",
                              "청계천 산책로는 쾌적했지만 근처 카페 직원은 불친절했다.")
        self.assertEqual(decision.sentiment, "positive")
        self.assertTrue(all("카페" not in quote for quote in decision.evidence))

    def test_business_heading_keeps_its_own_amenities_out_of_facility_sentiment(self):
        decision = self.judge("cheonggyecheon", "청계천 근처 카페 후기",
                              "카페에 들어갔다. 화장실은 정말 깨끗했다.")
        self.assertEqual((decision.relevance, decision.sentiment), ("irrelevant", None))

    def test_mixed_has_distinct_quotes_for_the_facility(self):
        decision = self.judge("gocheok-dome", "고척돔 시설 후기",
                              "고척돔 화장실은 깨끗했다. 고척돔 좌석은 불편했다.")
        self.assertEqual(decision.sentiment, "mixed")
        self.assertTrue(any("깨끗" in quote for quote in decision.evidence))
        self.assertTrue(any("불편" in quote for quote in decision.evidence))
        self.assertGreaterEqual(len(set(decision.evidence)), 2)

    def test_recruitment_near_facility_and_maintenance_complaint(self):
        ad = self.judge("cheonggyecheon", "청계천 옆 식당에서 홀 직원 모집",
                        "근무 시간과 지원 방법은 매장에 문의해 주세요.")
        self.assertEqual((ad.relevance, ad.sentiment), ("irrelevant", None))
        self.assertEqual(ad.exclusion_reason, "unrelated_recruitment")
        complaint = self.judge("cheonggyecheon", "청계천 청소 인력 충원이 필요합니다",
                               "청계천 산책로 관리 인력이 부족해서 이용하기 불편합니다.")
        self.assertEqual((complaint.relevance, complaint.sentiment), ("related", "negative"))
        hiring = self.judge("cheonggyecheon", "청계천 관리 인력 채용 공고",
                            "서울시설공단은 청계천 산책로를 관리할 직원을 모집합니다.")
        self.assertEqual((hiring.relevance, hiring.sentiment), ("related", "neutral"))

    def test_factual_operation_notice_and_missing_stance(self):
        notice = self.judge("gangbyeonbuk-ro", "강변북로 야간 공사 안내",
                            "강변북로 일부 차로를 23시부터 통제합니다.")
        self.assertEqual((notice.relevance, notice.sentiment), ("related", "neutral"))
        clipped = self.judge("cheonggyecheon", "청계천 산책로 이용 후기", "자세한 후기는 다음 글에서…")
        self.assertIsNone(clipped.sentiment)
        self.assertNotEqual(clipped.relevance, "irrelevant")

    def test_taxi_career_advice_is_excluded(self):
        title = "장애인콜택시 근무하셨던 분이나 하시고 계신분들 젊은 사람이 도전한다고 하면 추천하시나요"
        snippet = (title + "? 업무하실 때 힘드신건 어떤게 있을까요? 근무시간 외에 공부하시기에는 "
                   "괜찮으신지 궁금하네요.. 스케줄제라고 알고 있어서...")
        decision = self.judge("accessible-taxi", title, snippet)
        self.assertEqual((decision.relevance, decision.sentiment), ("irrelevant", None))
        self.assertTrue(decision.evidence)
        self.assertRegex(decision.reason, "근무|직업|직무|취업|구직|진로|채용")

    def test_favorable_working_conditions_are_not_rider_feedback(self):
        decision = self.judge("accessible-taxi", "장애인콜택시 운전원 근무 후기",
                              "복지가 좋았습니다. 교대근무는 생각보다 편했습니다.")
        self.assertEqual((decision.relevance, decision.sentiment), ("irrelevant", None))
        decision = self.judge("cheonggyecheon", "청계천 관리직 지원하려는데",
                              "야간 근무가 힘든가요? 급여나 복지는 만족하시나요?")
        self.assertEqual((decision.relevance, decision.sentiment), ("irrelevant", None))

    def test_service_questions_do_not_express_approval_or_disapproval(self):
        for question in ("장애인콜택시 이용 추천하시나요",
                         "장애인콜택시 예약은 불편한가요?",
                         "장애인콜택시 운영 시간 변경 공지가 있었나요?",
                         "장애인콜택시 배차가 빠르고 편리한지 궁금합니다.",
                         "장애인콜택시 이용하면 좋을까요?"):
            with self.subTest(question=question):
                decision = self.judge("accessible-taxi", question, "")
                self.assertEqual((decision.relevance, decision.sentiment), ("related", None))

    def test_question_heading_does_not_hide_rider_experience(self):
        decision = self.judge("accessible-taxi", "장애인콜택시 추천하시나요?",
                              "어제 직접 타 봤는데 배차가 너무 느려서 불편했습니다. 다들 만족하셨나요?")
        self.assertEqual((decision.relevance, decision.sentiment), ("related", "negative"))
        self.assertTrue(any("불편" in q for q in decision.evidence))
        self.assertTrue(all("추천" not in q and "만족" not in q for q in decision.evidence))
        decision = self.judge("accessible-taxi", "장애인콜택시 첫 이용",
                              "어제 예약은 불편했는데 오늘 배차는 편리한가요?")
        self.assertEqual((decision.relevance, decision.sentiment), ("related", "negative"))
        self.assertTrue(all("편리" not in q for q in decision.evidence))

    def test_working_conditions_do_not_hide_explicit_service_experiences(self):
        decision = self.judge("accessible-taxi", "장애인콜택시 근무 여건이 궁금합니다",
                              "승객으로 이용할 때 기사님이 휠체어 탑승을 도와주셔서 만족했습니다.")
        self.assertEqual((decision.relevance, decision.sentiment), ("related", "positive"))
        complaint = self.judge("accessible-taxi", "장애인콜택시 배차 문제",
                               "운전 인력이 부족해서 승객이 한 시간씩 기다립니다. 이용하기 너무 불편했습니다.")
        self.assertEqual((complaint.relevance, complaint.sentiment), ("related", "negative"))

    def test_direct_recommendation_is_still_positive(self):
        title = "장애인콜택시 이용을 추천합니다"
        decision = self.judge("accessible-taxi", title, "기사님이 친절했습니다.")
        self.assertEqual((decision.relevance, decision.sentiment), ("related", "positive"))
        self.assertTrue(any("추천" in q or "친절" in q for q in decision.evidence))
