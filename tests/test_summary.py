from datetime import date
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from opinion.summary import summarize, canonical_url


def post(i, channel="blog", day="2026-11-25"):
    return SimpleNamespace(channel=channel, url=f"https://example.com/post/{i}", source_id=str(i),
        title=f"제목 {i}", snippet="청계천 산책로가 쾌적하다", source_date=day,
        observed_at="2026-11-25T12:00:00+09:00", date_kind="unknown" if not day else "blog_posted")


def decide(status):
    relevance = {"held": "uncertain", "irrelevant": "irrelevant"}.get(status, "related")
    return SimpleNamespace(relevance=relevance, sentiment=status if status in ("positive","negative","mixed","neutral") else None,
        aspect="산책로", evidence=["청계천"], reason="근거 확인", exclusion_reason=None,
        error="처리 실패" if status=="failed" else None, model_id="mock", prompt_version="v1", latency_s=0)


class SummaryTests(unittest.TestCase):
    def summary(self, statuses, posts=None):
        items = posts if posts is not None else [post(i) for i in range(len(statuses))]
        batch=SimpleNamespace(posts=items, channels=[SimpleNamespace(channel="blog",status="ok",returned=len(items),total=len(items),error=None)], source="demo",observed_at="2026-11-25T12:00:00+09:00")
        with patch("opinion.summary.classify", side_effect=lambda f,p,m:decide(statuses[int(p.source_id)])) as fn:
            result=summarize(SimpleNamespace(id="a",name="청계천"),batch,SimpleNamespace(model_id="mock"))
        self.assertEqual(fn.call_count,result.counts["unique"])
        return result

    def test_counts_and_denominators(self):
        kinds=["positive"]*3+["negative"]+["neutral"]*5+["mixed","irrelevant","held","failed"]
        posts=[post(i) for i in range(len(kinds))]+[post(0)]
        summary=self.summary(kinds,posts)
        self.assertEqual([summary.counts[k] for k in ("fetched","duplicates","unique","completed")],[14,1,13,10])
        self.assertEqual(summary.positive_pct,30)
        self.assertEqual(summary.directional_positive_pct,75)
        self.assertEqual(len(summary.rows),13)
        self.assertEqual(len(summary.trend),14)
        self.assertEqual(summary.trend[-1]["positive"],3)

    def test_unknown_date_remains_in_channel_and_out_of_trend(self):
        a=post(0,"cafe",None)
        result=self.summary(["positive"],[a])
        self.assertEqual(result.undated,1)
        self.assertEqual(result.by_channel["cafe"]["positive"],1)
        self.assertFalse(any(day["positive"] for day in result.trend))

    def test_empty_and_tied(self):
        for statuses in ([],["neutral"],["irrelevant"]):
            summary=self.summary(statuses)
            self.assertIsNone(summary.directional_positive_pct)
        self.assertEqual(self.summary(["positive","negative"]).direction,"tie")

    def test_distinct_articles_same_title_and_tracking(self):
        ps=[post(0),post(1),post(0)]
        ps[1].title=ps[0].title
        ps[-1].url+="?utm_source=x#article"
        self.assertEqual(self.summary(["positive","negative"],ps).counts["unique"],2)
        self.assertNotEqual(canonical_url("https://a.kr/?id=2"),canonical_url("https://a.kr/?id=3"))

    def test_separate_facilities_reclassify_and_date_range(self):
        ps=[post(0,day="2026-11-01")]
        for s in ("negative","positive"):
            result=self.summary([s],ps)
            self.assertEqual(result.counts[s],1)
            self.assertTrue(all(day[s]==0 for day in result.trend))
