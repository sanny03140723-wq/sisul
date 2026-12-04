"""Discover new facility/document pairs, classify them, and save each result."""
from __future__ import annotations

import argparse
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from dataclasses import replace
from datetime import datetime, timedelta
from itertools import repeat
import json
from pathlib import Path
import sqlite3
import sys

from .archive import Archive
from .classify import classify
from .facilities import list_facilities, resolve_facilities
from .file_lock import FileLockBusy, exclusive_file_lock
from .local import LocalModel
from .paths import archive_path
from .source import KST, ChannelState, DemoSource, ENDPOINTS, NaverSource, naver_configured
from .summary import canonical_url


DEFAULT_MAX_PER_QUERY = 5
PENDING_PAGE_SIZE = 128


class CollectorBusy(RuntimeError):
    pass


@contextmanager
def writer_lock(db_path):
    """The OS releases this lock even on process death. Leave the lock inode in place."""
    path = Path(db_path).expanduser().resolve()
    try:
        with exclusive_file_lock(path.with_name(path.name + ".lock")):
            yield
    except FileLockBusy:
        raise CollectorBusy("이 데이터베이스의 수집·분석 작업이 이미 실행 중입니다.") from None


def _collect_channel(store, source, facility, channel, limit, observed_at, handle_page, stop=None):
    errors, totals, capped = [], {}, []
    fetched = 0
    pages = source.pages(facility, channel, limit, observed_at, stop=stop) if stop else         source.pages(facility, channel, limit, observed_at)
    for posts, state in pages:
        if posts:
            handle_page(posts)
        fetched += len(posts)
        totals.update(state.query_totals)
        capped += getattr(state, "capped", [])
        if state.error and state.error not in errors:
            errors.append(state.error)
    total = next(iter(totals.values()), None) if len(facility.queries) == 1 else None
    state = ChannelState(channel, "failed" if errors else "ok", fetched, total, " / ".join(errors) or None, totals,
                         list(dict.fromkeys(capped)))
    store.save_batch_state(source.name, facility, state, observed_at)
    return state


# Daily runs stop a query at the first page that is mostly already stored, or whose dated posts are
# all older than one day before the previous successful collection (late indexing margin).
KNOWN_SHARE = 0.5
LOOKBACK = timedelta(days=1)
# A post first seen in an early-morning run was written in the hours before it, i.e. the previous day.
FIRST_SEEN_SHIFT = timedelta(hours=2)
FIRST_SEEN_MAX_GAP = timedelta(hours=48)


def _incremental_plan(store, source, observed_at):
    """Return the date cutoff and whether café posts can be dated by first sighting."""
    meta = store.metadata(source.name)
    last = meta.get("last_successful_collection_at")
    if not last:
        return None, False
    previous, now = datetime.fromisoformat(last), datetime.fromisoformat(observed_at)
    cutoff = (previous.astimezone(KST) - LOOKBACK).date().isoformat()
    return cutoff, now - previous <= FIRST_SEEN_MAX_GAP


def run_collection(store, source, model, facilities, channels, *, max_per_query=DEFAULT_MAX_PER_QUERY,
                   max_analysis=None, workers=1, collect=True, analyze=True, progress=None, incremental=False):
    """Call with writer_lock held. Checkpoint each page before processing its new pairs.

    With `incremental`, each query stops at posts already collected instead of reading to the cap."""
    facilities = list(facilities)
    channels = tuple(dict.fromkeys(channels))
    if not facilities or not channels or not set(channels) <= set(ENDPOINTS):
        raise ValueError("수집할 시설과 채널을 선택하세요.")
    if not 1 <= max_per_query <= 1000 or not 1 <= workers <= 16:
        raise ValueError("검색어당 1~1,000건, 동시 판정 수 1~16개를 지정하세요.")
    if max_analysis is not None and max_analysis < 1:
        raise ValueError("실행당 최대 판정 건수는 1 이상이어야 합니다.")
    if not collect and not analyze:
        raise ValueError("수집 또는 분석 단계를 선택하세요.")
    if analyze and model is None:
        raise ValueError("분석에 사용할 판정기를 지정하세요.")
    stats = {"collect_requested": collect, "analyze_requested": analyze, "facilities": len(facilities),
             "analyzer": model.model_id if analyze else None,
             "fetched": 0, "observed_pairs": 0, "new_pairs": 0, "repeated_results": 0, "channel_failures": 0,
             "cached": 0, "analyzed": 0, "analysis_failures": 0, "analysis_limit_reached": False}
    store.init()
    observed_at = source.observation_time()
    cutoff, date_cafe = _incremental_plan(store, source, observed_at) if incremental and collect else (None, False)
    first_seen = (datetime.fromisoformat(observed_at) - FIRST_SEEN_SHIFT).date().isoformat()
    if incremental:
        stats.update(incremental=True, cutoff=cutoff, cafe_first_seen=first_seen if date_cafe else None,
                     capped_queries=0)
    run_id = store.start_run(source.name, observed_at, stats=stats)
    notes = []
    failed_urls = {facility.id: set() for facility in facilities}
    pool = None

    def process(facility, posts):
        if max_analysis is not None:
            posts = posts[:max_analysis - stats["analyzed"]]
        if not posts:
            return
        if progress:
            progress(f"{facility.name} · {len(posts):,}건 판정 중")
        # One page is already checkpointed. Commit its results together to avoid
        # opening and syncing SQLite for every individual classification.
        classify_many = pool.map if pool is not None else map
        decisions = list(classify_many(classify, repeat(facility), posts, repeat(model)))
        store.save_decisions(source.name, facility, zip(posts, decisions))
        stats["analyzed"] += len(decisions)
        for post, decision in zip(posts, decisions):
            if decision.error:
                stats["analysis_failures"] += 1
                failed_urls[facility.id].add(canonical_url(post.url))

    try:
        if analyze and workers > 1:
            pool = ThreadPoolExecutor(max_workers=workers)
        if collect:
            for facility in facilities:
                observed, completed = set(), set()

                def stop(posts, facility=facility):
                    if not posts:
                        return False
                    dated = [p.source_date for p in posts if p.source_date]
                    if cutoff and dated and max(dated) < cutoff:
                        return True
                    return store.known_count(source.name, facility, posts) >= KNOWN_SHARE * len(posts)

                def handle_page(posts):
                    if date_cafe:
                        posts = [replace(p, source_date=first_seen, date_kind="cafe_first_seen")
                                 if p.channel == "cafe" and not p.source_date else p for p in posts]
                    previous_seen, previous_cached = len(observed), len(completed)
                    fresh = store.stage_new_posts(source.name, facility, posts, publish_pending=not analyze,
                                                  observed=observed, completed=completed)
                    stats["fetched"] += len(posts)
                    stats["observed_pairs"] += len(observed) - previous_seen
                    stats["cached"] += len(completed) - previous_cached
                    stats["repeated_results"] = stats["fetched"] - stats["observed_pairs"]
                    stats["new_pairs"] += len(fresh)
                    if analyze:
                        process(facility, fresh)

                for channel in channels:
                    state = _collect_channel(store, source, facility, channel, max_per_query, observed_at, handle_page,
                                             stop if incremental else None)
                    if state.capped:
                        stats["capped_queries"] += len(state.capped)
                        notes.append(f"{facility.name} {channel}: 한도 도달(누락 가능) {', '.join(state.capped)}")
                    if state.status == "failed":
                        stats["channel_failures"] += 1
                        notes.append(f"{facility.name} {channel}: {state.error}")
                    if progress:
                        progress(f"{facility.name} {channel} · 조회 {state.returned:,}건"
                                 + (f" · {state.error}" if state.error else ""))
        if analyze:
            for facility in facilities:
                failed = failed_urls[facility.id]
                cursor = None
                while True:
                    remaining = None if max_analysis is None else max_analysis - stats["analyzed"]
                    limit = PENDING_PAGE_SIZE if remaining is None else min(PENDING_PAGE_SIZE, remaining + len(failed) + 1)
                    pending, cursor = store.pending_page(source.name, facility, channels, limit,
                                                         include_legacy=not collect, after=cursor)
                    eligible = [post for post in pending if canonical_url(post.url) not in failed]
                    process(facility, eligible)
                    if remaining is not None and len(eligible) > remaining:
                        stats["analysis_limit_reached"] = True
                        break
                    if len(pending) < limit:
                        break
                if stats["analysis_limit_reached"]:
                    break
            if progress:
                progress(f"신규 {stats['new_pairs']:,}건 · 기존 판정 재사용 {stats['cached']:,}건 · "
                         f"판정 {stats['analyzed']:,}건 · 실패 {stats['analysis_failures']:,}건")
                if stats["analysis_limit_reached"]:
                    progress(f"판정 한도 {max_analysis:,}건에 도달했습니다. 같은 명령으로 대기 글을 이어서 처리합니다.")
        status = "partial" if notes or stats["analysis_failures"] else "completed"
        if collect and stats["channel_failures"] == len(facilities)*len(channels) and not stats["fetched"]:
            status = "failed"
    except KeyboardInterrupt:
        store.finish_run(run_id, "interrupted", stats, "사용자가 작업을 중단했습니다.")
        raise
    except Exception as exc:
        store.finish_run(run_id, "failed", stats, f"작업 실패 ({type(exc).__name__})")
        raise
    finally:
        if pool is not None:
            pool.shutdown(wait=True, cancel_futures=True)
    store.finish_run(run_id, status, stats, " / ".join(notes) or None)
    return {"run_id": run_id, "source": source.name, "status": status, "stats": stats, "errors": notes}


def _facilities(values):
    catalog = list_facilities()
    if not values:
        return catalog
    selected = {}
    for text in values:
        matches = [f for f in catalog if f.id == text] or resolve_facilities(text)
        if len(matches) != 1:
            raise ValueError(f"시설을 하나로 지정하세요: {text}")
        selected[matches[0].id] = matches[0]
    return list(selected.values())


def _queries(path):
    """Read replacement search terms; facility IDs must exist and each list must be non-empty strings."""
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    known = {f.id for f in list_facilities()}
    if not isinstance(data, dict) or not data or not set(data) <= known:
        raise ValueError(f"검색어 파일의 시설 ID를 확인하세요: {', '.join(sorted(set(data) - known)) if isinstance(data, dict) else path}")
    for key, terms in data.items():
        if not isinstance(terms, list) or not terms or not all(isinstance(t, str) and t.strip() for t in terms):
            raise ValueError(f"{key}의 검색어 목록이 비어 있거나 잘못됐습니다.")
    return {key: [t.strip() for t in terms] for key, terms in data.items()}


def _analyzer(args):
    if args.collect_only:
        return None
    return LocalModel()


def main(argv=None):
    from .service import load_settings
    load_settings()
    parser = argparse.ArgumentParser(description="최신 검색 결과에서 새 글을 찾아 판정하고 저장합니다. 재실행하면 완료된 글은 건너뜁니다.")
    parser.add_argument("--source", choices=("naver", "demo"), default="naver")
    parser.add_argument("--db", type=Path, help="SQLite 저장 파일")
    parser.add_argument("--facility", action="append", help="시설 이름·별칭·ID (반복 가능, 기본값 전체)")
    parser.add_argument("--channels", nargs="+", choices=tuple(ENDPOINTS), default=list(ENDPOINTS))
    parser.add_argument("--queries-file", type=Path, metavar="JSON",
                        help="이번 실행에서 시설별 검색어를 대체할 JSON {시설ID: [검색어, ...]} (기본 대상은 파일의 시설)")
    parser.add_argument("--max-per-query", type=int, default=DEFAULT_MAX_PER_QUERY, metavar="1..1000",
                        help="검색어·채널당 수집 상한 (기본 %(default)s건)")
    parser.add_argument("--max-analysis", type=int, metavar="N",
                        help="이번 실행에서 분석할 최대 건수 (기본값 전체)")
    parser.add_argument("--workers", type=int, default=1, metavar="1..16",
                        help="동시 판정 작업 수 (기본 1)")
    parser.add_argument("--incremental", action="store_true",
                        help="일일 수집: 검색어마다 이미 받은 글에 닿으면 멈춤 (검색어당 최대 1,000건)")
    group = parser.add_mutually_exclusive_group()
    group.add_argument("--collect-only", action="store_true", help="검색 결과만 저장")
    group.add_argument("--analyze-only", action="store_true", help="네이버 조회 없이 저장된 자료만 분석")
    args = parser.parse_args(argv)
    if args.incremental and args.max_per_query == DEFAULT_MAX_PER_QUERY:
        args.max_per_query = 1000
    collect, analyze = not args.analyze_only, not args.collect_only
    if args.source == "naver" and collect and not naver_configured():
        parser.exit(2, "수집에 필요한 NAVER_CLIENT_ID와 NAVER_CLIENT_SECRET을 설정하세요.\n")
    db = archive_path(args.source, args.db)
    try:
        queries = _queries(args.queries_file) if args.queries_file else None
        source = NaverSource(queries=queries) if args.source == "naver" else DemoSource()
        model = _analyzer(args)
        facilities = _facilities(args.facility or (list(queries) if queries else None))
        with writer_lock(db):
            result = run_collection(Archive(db), source, model, facilities, args.channels,
                                    max_per_query=args.max_per_query, max_analysis=args.max_analysis, workers=args.workers,
                                    collect=collect, analyze=analyze, incremental=args.incremental,
                                    progress=lambda line: print(line, file=sys.stderr, flush=True))
    except KeyboardInterrupt:
        parser.exit(130, "중단했습니다. 저장된 글과 판정은 다음 실행에서 이어집니다.\n")
    except (CollectorBusy, ValueError, OSError, sqlite3.Error) as exc:
        parser.exit(2, f"배치 오류: {exc}\n")
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0 if result["status"] == "completed" else 1


if __name__ == "__main__":
    sys.exit(main())
