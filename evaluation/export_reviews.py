"""Write reviewer corrections as a gold set: evaluation/labels_reviewed.csv.

Corrections made on the original-post list are the most reliable labels the project has. This
export turns them into the same CSV shape as the other gold sets, so `python -m evaluation.calibrate`
measures rule precision with them and rule changes can be checked against them.

    python -m evaluation.export_reviews
"""
from __future__ import annotations

from contextlib import closing
import csv
from pathlib import Path
import sqlite3

from opinion.paths import archive_path

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "evaluation" / "labels_reviewed.csv"
FIELDS = ["dataset", "facility_id", "channel", "url", "title", "snippet", "gold_status", "category", "note"]


def export(source="naver", path=None, out=OUT):
    db = archive_path(source, path)
    with closing(sqlite3.connect(db)) as conn:
        if not conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='corrections'").fetchone():
            rows = []
        else:
            rows = conn.execute("""SELECT r.facility_id, r.channel, r.url, r.title, r.snippet, c.status, c.note
                FROM corrections c JOIN records r
                  ON r.source=c.source AND r.facility_id=c.facility_id AND r.document_key=c.document_key
                WHERE c.source=? ORDER BY c.corrected_at""", (source,)).fetchall()
    with open(out, "w", encoding="utf-8", newline="") as f:
        w = csv.writer(f)
        w.writerow(FIELDS)
        for facility, channel, url, title, snippet, status, note in rows:
            w.writerow(["live", facility, channel, url, title, snippet, status, "검수", note or ""])
    return len(rows)


if __name__ == "__main__":
    print(f"검수 라벨 {export()}건 → {OUT.relative_to(ROOT)}")
