"""Confidence tiers from the measured precision of judgment rules (config/confidence.json)."""
import sqlite3
import unittest

from opinion import confidence


class ConfidenceTests(unittest.TestCase):
    def test_rule_names_follow_the_decision_reason(self):
        self.assertEqual(confidence.rule_of("시설 침수·범람 피해를 다룹니다."), "flood")
        self.assertEqual(confidence.rule_of("청계천 관련 구절에서 긍정 표현을 확인했습니다."), "clause")
        self.assertEqual(confidence.rule_of(None), "other")

    def test_tiers_only_for_opinions(self):
        self.assertIsNone(confidence.tier("news", "neutral", "시설 운영에 관한 사실을 전달합니다."))
        self.assertIn(confidence.tier("news", "negative", "의회·감사·주민이 시설 운영을 지적합니다."), ("high", "medium", "low"))

    def test_sql_filter_matches_the_python_tier(self):
        rows = [("news", "negative", "의회·감사·주민이 시설 운영을 지적합니다."),
                ("blog", "negative", "청계천 관련 구절에서 불만이나 불편 표현을 확인했습니다."),
                ("blog", "positive", "청계천 관련 구절에서 긍정 표현을 확인했습니다."),
                ("news", "neutral", "시설 운영에 관한 사실을 전달합니다.")]
        conn = sqlite3.connect(":memory:")
        conn.execute("CREATE TABLE records (channel TEXT, status TEXT, decision TEXT)")
        conn.executemany("INSERT INTO records VALUES (?, ?, json_object('reason', ?))", rows)
        condition, args = confidence.trusted_sql(("negative", "mixed"))
        kept = set(conn.execute(f"SELECT channel, status FROM records r WHERE {condition}", args).fetchall())
        expected = {(ch, st) for ch, st, reason in rows
                    if st not in ("negative", "mixed") or confidence.tier(ch, st, reason) in ("high", "medium")}
        self.assertEqual(kept, expected)


if __name__ == "__main__":
    unittest.main()
