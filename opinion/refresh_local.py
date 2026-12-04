"""Recheck saved judgments of an earlier rule version against the current rules, entirely offline."""
import argparse
from collections import Counter
from contextlib import nullcontext
from dataclasses import asdict
import json
from pathlib import Path
import sqlite3

from .archive import Archive, _json, _POST_FIELDS, _scope, _status
from .classify import classify
from .collect import CollectorBusy, _facilities, writer_lock
from .local import LocalModel
from .paths import archive_path
from .service import load_settings
from .source import Post


DEFAULT_FROM = "rules-v1"
_MATERIAL = ("relevance", "sentiment", "aspect", "evidence", "reason", "exclusion_reason")


def refresh_local(path, facilities, *, url=None, apply=False, source="naver", from_version=DEFAULT_FROM):
    store = Archive(path)
    if not store.path.is_file():
        raise ValueError(f"수집 DB 파일을 찾을 수 없습니다: {store.path}")
    old_model = "local/" + from_version
    checked = 0
    transitions = Counter()
    changes, stamps = [], []
    model = LocalModel()
    url_filter = "AND url=?" if url is not None else ""
    url_args = (url,) if url is not None else ()
    # Use the same application lock as the collector. The preview only needs a read snapshot.
    lock = writer_lock(path) if apply else nullcontext()
    with lock:
        with store._read() as conn:
            for facility in facilities:
                rows = conn.execute(f"""
                    SELECT document_key,content_sig,status,decision,{','.join(_POST_FIELDS)} FROM records
                    WHERE source=? AND facility_id=? AND model_id=? AND prompt_version=?
                      AND decision IS NOT NULL AND status NOT IN ('pending','failed') {url_filter}
                    """, (source, facility.id, old_model, from_version, *url_args))
                for row in rows:
                    checked += 1
                    old = json.loads(row["decision"])
                    post = Post(**{name: row[name] for name in _POST_FIELDS})
                    decision = classify(facility, post, model)
                    if decision.error:
                        raise ValueError(f"새 규칙의 판정을 검증하지 못했습니다: {decision.error}")
                    status = _status(decision)
                    if status == row["status"] and all(old.get(k) == getattr(decision, k) for k in _MATERIAL):
                        # The same verdict, now attributed to the current rules.
                        if apply and model.model_id != old_model:
                            stamps.append((model.model_id, decision.prompt_version, source, facility.id,
                                           row["document_key"], row["content_sig"], old_model, from_version))
                        continue
                    transitions[f"{row['status']} -> {status}"] += 1
                    if apply:
                        changes.append((_json(asdict(decision)), status, model.model_id, decision.prompt_version,
                                        _scope(facility), source, facility.id, row["document_key"], row["content_sig"],
                                        row["status"], row["decision"], old_model, from_version))
        if changes or stamps:
            with store._write() as conn:
                conn.execute("BEGIN IMMEDIATE")
                conn.executemany("""
                    UPDATE records SET model_id=?,prompt_version=?
                    WHERE source=? AND facility_id=? AND document_key=? AND content_sig=? AND model_id=? AND prompt_version=?
                    """, stamps)
                changed = conn.executemany("""
                    UPDATE records SET decision=?,status=?,model_id=?,prompt_version=?,scope_sig=?
                    WHERE source=? AND facility_id=? AND document_key=? AND content_sig=?
                      AND status=? AND decision=? AND model_id=? AND prompt_version=?
                    """, changes)
                if changed.rowcount != len(changes):
                    raise ValueError("판정 중 기존 자료가 변경되어 갱신을 취소했습니다. 다시 실행하세요.")
    return {"apply": apply, "checked": checked, "changed": sum(transitions.values()), "updated": len(changes),
            "restamped": len(stamps),
            "transitions": dict(sorted(transitions.items()))}


def main(argv=None):
    parser = argparse.ArgumentParser(description="이전 규칙 버전의 판정을 현재 규칙으로 다시 확인합니다.")
    parser.add_argument("--db", type=Path, help="수집 DB 경로")
    parser.add_argument("--source", choices=("naver", "demo"), default="naver", help="갱신할 자료 출처")
    parser.add_argument("--from", dest="from_version", default=DEFAULT_FROM, metavar="VERSION",
                        help="다시 판정할 이전 규칙 버전 (기본 %(default)s, 예: rules-v2)")
    parser.add_argument("--facility", action="append", help="시설 이름 또는 ID (반복 가능, 기본 전체)")
    parser.add_argument("--url", help="DB에 저장된 원문 URL과 정확히 일치하는 게시물만 확인합니다.")
    parser.add_argument("--apply", action="store_true", help="달라진 판정을 저장합니다. 생략하면 변경 건수만 표시합니다.")
    args = parser.parse_args(argv)
    load_settings()
    try:
        report = refresh_local(archive_path(args.source, args.db), _facilities(args.facility),
                               url=args.url, apply=args.apply, source=args.source, from_version=args.from_version)
    except (ValueError, OSError, CollectorBusy, sqlite3.Error) as exc:
        parser.exit(2, f"판정 갱신 오류: {exc}\n")
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
