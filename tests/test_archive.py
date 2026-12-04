from contextlib import closing
import json
import sqlite3
import tempfile
import unittest
from dataclasses import replace
from pathlib import Path

from opinion.archive import Archive
from opinion.classify import Decision
from opinion.facilities import resolve_facilities
from opinion.source import Post, ChannelState

T0 = '2026-11-23T12:00:00+09:00'
T1 = '2026-11-25T12:00:00+09:00'


def article(n, channel="blog", **changes):
    return replace(Post(channel, str(n), f'https://test.example/{n}', f'제목 {n}',
                        '청계천 산책로 조명이 밝다', '2026-11-24' if channel != 'cafe' else None,
                        'blog_posted' if channel != 'cafe' else 'unknown', T0), **changes)


def judged(status="positive", **changes):
    return replace(Decision('related', status, '조명', ['조명이 밝다'], '산책로 평가', None,
                            model_id='local/rules-v2', prompt_version='prompt'), **changes)


class ArchiveTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.path=Path(self.tmp.name)/'later'/'corpus.db'
        self.db=Archive(self.path)
        self.a=resolve_facilities('청계천')[0]
        self.b=resolve_facilities('따릉이')[0]

    def test_before_collection_read_needs_no_files(self):
        result=self.db.query('naver', keyword='산책')
        self.assertFalse(result['archive_ready'])
        self.assertIsNone(result['last_run'])
        self.assertFalse(self.path.parent.exists())
        self.assertEqual(result['pages'], 0)

    def test_incremental_checkpoint_publishes_only_with_decision(self):
        self.db.init()
        post = article(20)
        changed = replace(post, title="같은 글의 다른 검색 제목", observed_at=T1)
        self.assertEqual(self.db.stage_new_posts("naver", self.a, [post, changed]), [post])
        self.assertEqual(self.db.query("naver")["rows"], [])
        restarted = Archive(self.path)
        self.assertEqual(restarted.pending_new_posts("naver", self.a, ["blog"], 1), [post])
        self.assertEqual(restarted.pending_new_posts("naver", self.a, ["news"], 1), [])
        # Failure to serialize the judgment must roll back promotion out of the inbox.
        with self.assertRaises(ValueError):
            restarted.save_decision("naver", self.a, post, judged(latency_s=float("nan")))
        self.assertEqual(restarted.query("naver")["rows"], [])
        self.assertEqual(restarted.pending_new_posts("naver", self.a, ["blog"], 1), [post])
        restarted.save_decision("naver", self.a, post, judged())
        self.assertEqual(restarted.stage_new_posts("naver", self.a, [changed]), [])
        self.assertEqual(restarted.pending_new_posts("naver", self.a, ["blog"], 10), [])
        row = restarted.query("naver")["rows"][0]
        self.assertEqual((row["title"], row["observed_at"]), (post.title, post.observed_at))
        self.assertEqual(restarted.stage_new_posts("naver", self.b, [post]), [post])

    def test_incremental_recovery_includes_failed_and_collect_only_rows_once(self):
        self.db.init()
        first, second, third = article(21), article(22), article(23)
        self.db.stage_posts("naver", self.a, [first, second])
        self.db.save_decision("naver", self.a, first, judged(None, error="오류"))
        self.assertEqual(self.db.stage_new_posts("naver", self.a, [first, second, third]), [third])
        self.db.stage_posts("naver", self.a, [third])
        self.assertEqual(self.db.pending_new_posts("naver", self.a, ["blog"], 2), [second, third])
        self.assertEqual(self.db.pending_new_posts("naver", self.a, ["blog"], 10), [second, third, first])
        self.db.save_decision("naver", self.a, first, judged())
        self.assertEqual(self.db.pending_new_posts("naver", self.a, ["blog"], 10), [second, third])

    def test_incremental_run_only_adopts_rediscovered_legacy_work_and_keeps_failure_retryable(self):
        self.db.init()
        untouched, found, fresh = article(41), article(42), article(43)
        self.db.stage_posts("naver", self.a, [untouched, found])
        def pending(include_legacy=False):
            return Archive(self.path).pending_new_posts("naver", self.a, ["blog"], 10, include_legacy=include_legacy)
        self.assertEqual(pending(), [])
        self.assertEqual(pending(True), [untouched, found])
        later_summary = replace(found, snippet="재검색 시 바뀐 요약", observed_at=T1)
        self.assertEqual(self.db.stage_new_posts("naver", self.a, [later_summary, fresh]), [fresh])
        self.assertEqual(pending(), [found, fresh])
        self.db.save_decision("naver", self.a, found, judged(None, error="통신 오류"))
        self.assertEqual(pending(), [fresh, found])
        self.db.save_decision("naver", self.a, found, judged())
        self.assertEqual(pending(), [fresh])
        self.db.save_decision("naver", self.a, fresh, judged(None, error="통신 오류"))
        self.assertEqual(pending(), [fresh])
        self.db.save_decision("naver", self.a, fresh, judged())
        self.assertEqual(pending(), [])
        self.assertEqual(pending(True), [untouched])

    def test_collect_only_promotes_queue_preserves_completed_and_reports_first_sightings(self):
        self.db.init()
        old, queued, fresh = article(24), article(25), article(26)
        self.db.save_decision("naver", self.a, old, judged())
        self.db.stage_new_posts("naver", self.a, [queued])
        changed = replace(queued, title="제목 변경", observed_at=T1)
        alternate = replace(old, snippet="다른 요약")
        observed, completed = set(), set()
        options = dict(publish_pending=True, observed=observed, completed=completed)
        added = self.db.stage_new_posts("naver", self.a, [alternate, changed, fresh], **options)
        self.assertEqual(added, [fresh])
        rows = {r["url"]: r for r in self.db.query("naver")["rows"]}
        self.assertEqual(rows[old.url]["snippet"], old.snippet)
        self.assertEqual(rows[queued.url]["title"], queued.title)
        self.assertEqual(self.db.pending_new_posts("naver", self.a, ["blog"], 10), [queued, fresh])
        self.db.save_decision("naver", self.a, fresh, judged())
        self.assertEqual(self.db.stage_new_posts("naver", self.a, [fresh, old], **options), [])
        self.assertEqual(observed, {p.url for p in (old, queued, fresh)})
        self.assertEqual(completed, {old.url})
        # An identity bridge changes the surviving key while tracking the same completed work.
        self.db.stage_new_posts("naver", self.a, [replace(old, url=queued.url)], **options)
        self.assertEqual(observed, {queued.url, fresh.url})
        self.assertEqual(completed, {queued.url})

    def test_late_identity_bridge_drops_duplicate_work_and_keeps_completed_record(self):
        self.db.init()
        first, second = article(30), article(31)
        bridge = replace(first, url=second.url, observed_at=T1)
        self.assertEqual(self.db.stage_new_posts("naver", self.a, [first, second, bridge]), [first])
        self.assertEqual(self.db.pending_new_posts("naver", self.a, ["blog"], 10), [first])
        self.db.save_decision("naver", self.a, first, judged())
        # Add a third, independent URL with both a newer pending record and another facility's inbox entry.
        third = article(32, observed_at=T1)
        self.db.stage_posts("naver", self.a, [third])
        self.db.stage_new_posts("naver", self.b, [third, first])
        self.assertEqual(self.db.stage_new_posts("naver", self.a, [replace(first, url=third.url)]), [])
        self.assertEqual(self.db.pending_new_posts("naver", self.a, ["blog"], 10), [])
        self.assertEqual(len(self.db.pending_new_posts("naver", self.b, ["blog"], 10)), 1)
        self.assertEqual(self.db.query("naver")["counts"]["positive"], 1)

    def test_shared_article_keeps_independent_facility_judgments(self):
        self.db.init()
        p=article(1)
        self.db.save_decision('demo', self.a, p, judged())
        self.db.save_decision('demo', self.b, p, judged('negative'))
        other=article(2, channel='cafe')
        self.db.save_decision('demo', self.a, other, judged('neutral'))
        res=self.db.query('demo',keyword='산책로',status='negative',page_size=1)
        self.assertEqual((res['documents'],res['counts']['unique'],res['total_rows']), (2,3,1))
        self.assertEqual(res['rows'][0]['facility_name'],self.b.name)
        self.assertEqual(res['undated'],1)
        self.assertEqual(self.db.query('demo', facility_id=self.a.id,channels=['cafe'])['counts']['unique'],1)
        self.assertEqual(self.db.query('naver')['counts']['unique'],0)
        for text in ('%', '_', "' OR 1=1 --"):
            self.assertEqual(self.db.query('demo',keyword=text)['total_rows'],0)
        self.assertEqual(self.db.query('demo',page_size=2,page=99)['page'],2)

    def test_prune_keeps_recent_and_reviewed_posts(self):
        from datetime import date
        self.db.init()
        old, recent, reviewed = article(1, source_date='2026-10-20'), article(2, source_date='2026-11-20'), article(3, source_date='2026-10-01')
        undated_old = article(4, channel='cafe', observed_at='2026-10-15T09:00:00+09:00')
        for post in (old, recent, reviewed, undated_old):
            self.db.save_decision('naver', self.a, post, judged('negative'))
        key = self.db.query('naver', page_size=10)['rows']
        reviewed_key = next(r['document_key'] for r in key if r['url'].endswith('/3'))
        self.db.correct('naver', self.a.id, reviewed_key, 'neutral')
        stale = article(5, source_date='2026-10-02')
        self.db.stage_new_posts('naver', self.a, [stale])
        pruned = self.db.prune('naver', 30, today=date(2026, 12, 1))
        self.assertEqual((pruned['cutoff'], pruned['records'], pruned['inbox']), ('2026-11-01', 2, 1))
        left = sorted(r['url'][-1] for r in self.db.query('naver', page_size=10)['rows'])
        self.assertEqual(left, ['2', '3'])
        with closing(sqlite3.connect(self.path)) as conn:
            keys = {k for (k,) in conn.execute("SELECT document_key FROM records UNION SELECT document_key FROM inbox")}
            self.assertTrue({k for (k,) in conn.execute("SELECT document_key FROM aliases")} <= keys)

    def test_pending_retry_changed_text_does_not_show_old_evidence(self):
        self.db.init()
        p=article(2)
        self.db.stage_posts('naver',self.a,[p,replace(p,url=p.url+'?utm_source=test')])
        pending=lambda: self.db.pending_posts('naver', self.a, 'local/rules-v2','prompt')
        self.assertEqual(len(pending()),1)
        self.assertEqual(self.db.query('naver')['counts']['pending'],1)
        self.db.save_decision('naver',self.a,p,judged())
        self.assertEqual(pending(),[])
        self.assertIsNotNone(self.db.cached_decision('naver',self.a,p,'local/rules-v2','prompt'))
        self.assertIsNone(self.db.cached_decision('naver',self.a,p,'new','prompt'))
        p2=replace(p,snippet='다른 내용',observed_at=T1)
        self.db.stage_posts('naver',self.a,[p2])
        self.assertEqual(self.db.query('naver')['rows'][0]['evidence'],[])
        self.assertEqual(pending()[0].snippet,'다른 내용')
        self.db.save_decision('naver',self.a,p,judged()) # late result of old input
        self.assertEqual(self.db.query('naver')['counts']['pending'],1)
        self.db.save_decision('naver',self.a,p2,judged(None,error='통신 오류'))
        self.assertEqual(self.db.query('naver')['counts']['failed'],1)
        self.assertEqual(len(pending()),1)
        self.assertEqual(self.db.pending_posts('naver',self.a,'local/rules-v2','prompt',['cafe']),[])
        self.db.save_decision('naver',self.a,p2,judged('neutral',evidence=['다른 내용']))
        self.assertEqual(pending(),[])
        self.assertEqual(len(self.db.pending_posts('naver',replace(self.a,scope='범위 변경'),'local/rules-v2','prompt')),1)

    def test_late_decision_cannot_replace_newer_same_second_input(self):
        self.db.init()
        p=article(1)
        self.db.stage_posts('naver',self.a,[p])
        revised=replace(p,snippet='수정된 글')
        self.db.stage_posts('naver',self.a,[revised])
        self.db.save_decision('naver',self.a,p,judged())
        row=self.db.query('naver')['rows'][0]
        self.assertEqual((row['status'],row['snippet'],row['evidence']),('pending','수정된 글',[]))

    def test_retry_interrupted_run_keeps_staged_raw_and_completes(self):
        self.db.init()
        self.db.start_run('demo',T0)
        self.db.stage_posts('demo',self.a,[article(10)])
        reopened=Archive(self.path)
        before=reopened.query('demo')
        self.assertEqual(before['last_run']['status'],'running')
        self.assertEqual(before['rows'][0]['status'],'pending')
        second=reopened.start_run('demo',T1)
        self.assertGreater(second,before['last_run']['id'])
        retrieved=reopened.pending_posts('demo',self.a,'local/rules-v2','prompt')
        self.assertEqual(retrieved, [article(10)])
        reopened.save_decision('demo',self.a,retrieved[0],judged())
        reopened.finish_run(second,'completed',{'reused':1},observed_at=T1)
        self.assertEqual(reopened.query('demo')['counts']['completed'],1)

    def test_original_and_redirect_links_do_not_double_count(self):
        self.db.init()
        old=article(8,url='https://redirect.example/8',source_id='naver/8',channel='news')
        new=replace(old,url='https://press.example/8',observed_at=T1)
        self.db.save_decision('naver', self.a,old,judged())
        self.db.stage_posts('naver',self.a,[new])
        self.assertIsNotNone(self.db.cached_decision('naver',self.a,new,'local/rules-v2','prompt'))
        self.assertEqual(self.db.query('naver')['documents'],1)

    def test_link_bridge_collapses_two_previously_separate_documents(self):
        self.db.init()
        first=article(11, source_id='a')
        second=article(12, source_id='b')
        self.db.save_decision('naver',self.a,first,judged())
        self.db.save_decision('naver',self.a,second,judged())
        self.db.save_decision('naver',self.b,first,judged('negative'))
        bridge=replace(first, url=second.url, observed_at=T1, snippet='검색 문맥이 달라짐')
        self.db.stage_posts('naver',self.a,[],duplicate_posts=[bridge])
        r=self.db.query('naver')
        self.assertEqual((r['counts']['unique'],r['documents']), (2,1))
        self.assertEqual(r['counts']['pending'],0)
        self.assertTrue(all(row['snippet']!='검색 문맥이 달라짐' for row in r['rows']))

    def test_analyze_only_never_implies_collection(self):
        self.db.init()
        run=self.db.start_run('naver', T0)
        self.db.finish_run(run,'completed',{'collect_requested':False},observed_at=T1)
        data=self.db.metadata('naver')
        self.assertFalse(data['archive_ready'])
        self.assertIsNone(data['last_collected_at'])
        self.db.save_batch_state('naver',self.a,ChannelState('blog','ok',0,0), T1)
        self.assertTrue(self.db.metadata('naver')['archive_ready'])
        self.assertEqual(self.db.metadata('naver')['last_successful_collection_at'],T1)

    def test_legacy_archive_is_searchable_without_changing_schema(self):
        self.db.init()
        first=self.db.start_run('naver',T0)
        self.db.save_batch_state('naver',self.a,ChannelState('blog','ok',0,0),T0)
        self.db.finish_run(first,'completed',{'fetched':0,'channel_failures':0},observed_at=T0)
        with closing(sqlite3.connect(self.path)) as conn, conn:
            conn.execute("DROP TABLE collection_success")
        self.assertTrue(self.db.query('naver')['archive_ready'])
        meta=self.db.metadata('naver')
        self.assertEqual(meta['last_successful_collection_at'],T0)
        self.assertEqual(meta['last_collection_run']['id'],first)
        with closing(sqlite3.connect(self.path)) as conn, conn:
            self.assertIsNone(conn.execute("SELECT 1 FROM sqlite_master WHERE name='collection_success'").fetchone())

    def test_latest_analysis_cannot_mask_the_latest_failed_collection(self):
        self.db.init()
        first=self.db.start_run('naver',T0,stats={'collect_requested':True})
        self.db.save_batch_state('naver',self.a,ChannelState('blog','failed',0,None,'DNS'),T0)
        self.db.finish_run(first,'failed',{'channel_failures':1},error='DNS',observed_at=T0)
        second=self.db.start_run('naver',T1,stats={'collect_requested':False})
        self.db.finish_run(second,'completed',{'collect_requested':False},observed_at=T1)
        data=self.db.metadata('naver')
        self.assertEqual(data['last_run']['id'],second)
        self.assertEqual(data['last_collected_at'],T0)
        self.assertEqual((data['last_collection_run']['id'],data['last_collection_run']['error']),(first,'DNS'))

    def test_runs_channel_errors_and_old_rows_survive_restart(self):
        self.db.init()
        run=self.db.start_run('naver',T0)
        self.db.save_decision('naver',self.a,article(1),judged())
        self.db.finish_run(run,'completed',{'fetched':1},observed_at=T0)
        run=self.db.start_run('naver',T1)
        self.db.save_batch_state('naver',self.a,ChannelState('blog','failed',0,None,'DNS'),T1)
        self.db.finish_run(run,'failed',{'fetched':0},error='수집 실패',observed_at=T1)
        res=Archive(self.path).query('naver',self.a.id)
        self.assertTrue(res['archive_ready'])
        self.assertEqual(res['last_run']['status'],'failed')
        self.assertEqual(res['last_collected_at'],T1)
        self.assertEqual(res['last_data_at'],T0)
        self.assertEqual(res['counts']['completed'],1)
        self.assertEqual(next(c for c in res['channels'] if c['channel']=='blog')['status'],'failed')
