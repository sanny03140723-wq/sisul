"""Archive locations shared by the collection command and both read-only dashboards."""
import os
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def archive_path(source: str, path=None) -> Path:
    if source not in ("naver", "demo"):
        raise ValueError("지원하지 않는 보관 자료입니다.")
    env_name = "OPINION_ARCHIVE_DB" if source == "naver" else "OPINION_DEMO_DB"
    default = "opinion.sqlite3" if source == "naver" else "demo-archive.sqlite3"
    value = Path(path or os.getenv(env_name) or ROOT / "data" / default).expanduser()
    return value.resolve()
