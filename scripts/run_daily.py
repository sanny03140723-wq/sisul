"""Daily collection entry point for the scheduler (01:00 KST).

Runs an incremental collection and judgment of all facilities, then deletes collected posts
older than 30 days (posts a reviewer corrected are kept) and rebuilds the offline preview
in 미리보기/. Output goes to
data/logs/collect-YYYYMMDD.log; logs older than 90 days are removed. Exit code follows the
collection: 0 completed, 1 partial or failed, 2 configuration error.
"""
from contextlib import redirect_stderr, redirect_stdout
from datetime import datetime, timedelta
import os
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "scripts"))
os.chdir(ROOT)

from opinion.archive import Archive  # noqa: E402
from opinion.collect import main  # noqa: E402
from opinion.paths import archive_path  # noqa: E402
from opinion.source import KST  # noqa: E402

LOG_DIR = ROOT / "data" / "logs"
KEEP_DAYS = 90          # collection logs
KEEP_DATA_DAYS = 30     # collected posts


def run():
    LOG_DIR.mkdir(parents=True, exist_ok=True)
    now = datetime.now(KST)
    log = LOG_DIR / f"collect-{now:%Y%m%d}.log"
    with log.open("a", encoding="utf-8") as out, redirect_stdout(out), redirect_stderr(out):
        print(f"=== 일일 수집 시작 {now.isoformat(timespec='seconds')} ===", flush=True)
        try:
            code = main(["--incremental", "--workers", "4"])
        except SystemExit as exc:
            code = exc.code if isinstance(exc.code, int) else 2
        if code in (0, 1):
            try:
                pruned = Archive(archive_path("naver")).prune("naver", KEEP_DATA_DAYS)
                print(f"보관 기간 정리: {pruned['cutoff']} 이전 판정 {pruned['records']:,}건 · 대기 {pruned['inbox']:,}건 삭제",
                      flush=True)
            except Exception as exc:  # cleanup must never turn a good collection into a failure
                print(f"보관 기간 정리 실패: {type(exc).__name__}: {exc}", flush=True)
            try:
                import build_snapshot
                built = build_snapshot.build(ROOT / "미리보기")
                print(f"미리보기 갱신: {built['built_label']} 기준 · 글 {len(built['rows']):,}건", flush=True)
            except (Exception, SystemExit) as exc:
                print(f"미리보기 갱신 실패: {type(exc).__name__}: {exc}", flush=True)
        print(f"=== 종료 코드 {code} · {datetime.now(KST).isoformat(timespec='seconds')} ===", flush=True)
    cutoff = now - timedelta(days=KEEP_DAYS)
    for old in LOG_DIR.glob("collect-*.log"):
        try:
            if datetime.strptime(old.stem[8:], "%Y%m%d").replace(tzinfo=KST) < cutoff:
                old.unlink()
        except ValueError:
            continue
    return code


if __name__ == "__main__":
    sys.exit(run())
