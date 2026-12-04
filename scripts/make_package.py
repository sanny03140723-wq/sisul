"""Zip this folder for hand-over, always without API keys.

    python scripts/make_package.py            # code, preview pages and the collection DB
    python scripts/make_package.py --no-data  # code and preview pages only

The zip is written next to the folder. The preview pages are rebuilt first so they show the
latest data. .env is replaced by the empty template; logs, caches and SQLite side files are
left out. The DB is copied through SQLite so a running server or collection cannot leave it
half-written.
"""
from __future__ import annotations

import argparse
from datetime import datetime
from pathlib import Path
import sqlite3
import sys
import tempfile
import zipfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import build_snapshot  # noqa: E402

SKIP_DIRS = {"__pycache__", "logs", ".venv", ".pytest_cache", ".git"}
SKIP_SUFFIXES = (".pyc", ".sqlite3-wal", ".sqlite3-shm", ".lock")
DB = Path("data") / "opinion.sqlite3"


def included(rel: Path):
    if set(rel.parts) & SKIP_DIRS or rel.name == ".env" or rel.name.endswith(SKIP_SUFFIXES):
        return False
    return rel != DB  # added separately through SQLite


def package(out: Path, data=True, top=None):
    build_snapshot.build(ROOT / "미리보기")
    template = (ROOT / ".env.example").read_text(encoding="utf-8")
    if any(line.partition("=")[2].strip() for line in template.splitlines() if not line.startswith("#")):
        raise SystemExit(".env.example에 값이 들어 있습니다. 키 이름만 남기세요.")
    top = top or ROOT.name
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED, compresslevel=9) as zf:
        for path in sorted(ROOT.rglob("*")):
            rel = path.relative_to(ROOT)
            if path.is_file() and included(rel):
                zf.write(path, f"{top}/{rel.as_posix()}")
        zf.writestr(f"{top}/.env", template)
        if data and (ROOT / DB).is_file():
            with tempfile.TemporaryDirectory() as tmp:
                copy = Path(tmp) / "opinion.sqlite3"
                src, dst = sqlite3.connect(f"{(ROOT / DB).as_uri()}?mode=ro", uri=True), sqlite3.connect(copy)
                try:
                    src.backup(dst)
                finally:
                    dst.close()
                    src.close()
                zf.write(copy, f"{top}/{DB.as_posix()}")
    return out


def main(argv=None):
    parser = argparse.ArgumentParser(description="전달용 압축 파일 만들기 (API 키 제외)")
    parser.add_argument("--no-data", action="store_true", help="수집 DB를 빼고 묶습니다")
    parser.add_argument("--name", help="압축 파일과 그 안 폴더의 이름 (기본: 이 폴더 이름). 예: 서울시설공단_여론_대시보드_v2")
    args = parser.parse_args(argv)
    suffix = "_자료제외" if args.no_data else ""
    name = args.name or ROOT.name
    out = ROOT.parent / f"{name}_{datetime.now():%Y%m%d}{suffix}.zip"
    package(out, data=not args.no_data, top=name)
    print(f"만들었습니다: {out} ({out.stat().st_size / 1e6:.1f}MB)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
