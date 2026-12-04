"""Build the offline preview: one self-contained HTML file that shows the dashboard and the
original-post list as of the last collection, without Python, a server or the internet.

    python scripts/build_snapshot.py            # writes 미리보기/대시보드.html

The file embeds the judged posts of the archive (titles, snippets, links, evidence), both page
templates and dashboard/snapshot.js, which answers the dashboard's /api calls in the browser the
same way opinion/monitor.py does on the server. It shows the dashboard, or the post list with
?view=posts, so it needs no sibling file and also works when opened straight from a zip viewer.
Correction buttons are hidden; the data stays fixed.
"""
from __future__ import annotations

import argparse
import base64
from datetime import datetime
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from opinion import monitor  # noqa: E402
from opinion.archive import Archive  # noqa: E402
from opinion.confidence import tier  # noqa: E402
from opinion.facilities import list_facilities  # noqa: E402
from opinion.paths import archive_path  # noqa: E402
from opinion.service import facility_results  # noqa: E402

DASHBOARD = ROOT / "dashboard"
OUTPUT = "대시보드.html"
VIEWS = ("monitor", "posts")
TEXT = ("positive", "negative", "neutral", "mixed")
OPINIONS = ("positive", "negative", "mixed")


def snapshot_data(db=None, source="naver"):
    """Everything snapshot.js needs, read from the archive in one transaction."""
    catalog = {f.id: f for f in list_facilities()}
    is_name = monitor._name_filter(catalog)
    archive = Archive(archive_path(source, db))
    monitor._ensure_schema(archive)
    with archive._read() as conn:
        meta = archive._metadata(conn, source)
        period = monitor._period(conn, meta, source, 14)
        if not period:
            raise SystemExit("저장된 판정이 없습니다. 먼저 수집하세요.")
        _, _, reference, earliest, partial, _ = period
        cafe = dict(conn.execute(f"""
            SELECT facility_id, COUNT(*) FROM records INDEXED BY records_facility_summary
            WHERE source=? AND channel='cafe' AND status IN {monitor.OPINION} AND source_date IS NULL
            GROUP BY facility_id""", (source,)).fetchall())
        found = conn.execute(f"""
            SELECT r.facility_id, r.facility_name, r.channel, r.source_date, r.observed_at, r.title, r.snippet, r.url,
                   {monitor._STATUS} AS status, r.status AS judged, r.decision, r.document_key,
                   c.status IS NOT NULL AS reviewed
            FROM {monitor._JOINED}
            WHERE r.source=? AND r.source_date IS NOT NULL AND r.source_date<=? AND {monitor._STATUS} IN {monitor.RELEVANT}""",
                             (source, reference.isoformat() if not partial else partial)).fetchall()
    rows = []
    for r in found:
        decision = json.loads(r["decision"]) if r["decision"] else {}
        reason = decision.get("reason")
        # The dashboard's confidence filter (_confident_rows) only sees a reason for opinion judgments.
        build_reason = reason if r["judged"] in OPINIONS else None
        row = {"f": r["facility_id"], "ch": r["channel"], "d": r["source_date"], "o": r["observed_at"],
               "s": r["status"], "k": r["document_key"],
               "tr": monitor._trusted(r["channel"], r["status"], build_reason)}
        if r["facility_name"] != catalog[r["facility_id"]].name:
            row["fn"] = r["facility_name"]
        if r["reviewed"]:
            row["rv"] = 1
        if r["status"] in TEXT:
            evidence = decision.get("evidence") or [""]
            row.update(fn=r["facility_name"], t=r["title"], sn=r["snippet"], u=r["url"], ev=evidence[0][:120],
                       re=reason or "", j=r["judged"], ti=tier(r["channel"], r["judged"], reason),
                       tp=r["judged"] not in monitor.FILTERED or tier(r["channel"], r["judged"], reason) in ("high", "medium"))
            if decision.get("aspect"):
                row["as"] = decision["aspect"]
        if r["status"] in TEXT:      # keywords, also for the post list's evidence-word search
            row["tk"] = sorted(monitor._tokens(" ".join(decision.get("evidence") or []), is_name))
        rows.append(row)
    collected = meta.get("last_collected_at")
    label = datetime.fromisoformat(collected).strftime("%Y-%m-%d %H:%M 수집") if collected else "저장 자료"
    return {
        "built_label": label, "source": source, "meta": meta, "reference": reference.isoformat(), "earliest": earliest.isoformat(),
        "partial": partial, "cafe": cafe, "divisions": monitor.DIVISIONS,
        "catalog": [{"id": f.id, "name": f.name, "aliases": list(f.aliases), "match_names": list(f.match_names)}
                    for f in catalog.values()],
        "facilities": facility_results(""), "rows": rows,
    }


def _script(text):
    return "<script>" + text.replace("</script", "<\\/script") + "</script>"


_TAG_CSS = """
.snapshot-tag { position: fixed; left: 16px; bottom: 16px; z-index: 50; padding: 6px 12px; border-radius: 999px;
  background: var(--surface, #fff); color: var(--text-2, #444); border: 1px solid var(--line, #ddd);
  font-size: 12px; font-weight: 600; box-shadow: 0 4px 14px rgba(0,0,0,.12); }
"""


def page(name):
    """One view as a complete HTML document; the data is defined once by the loader around it."""
    html = (DASHBOARD / f"{name}.html").read_text(encoding="utf-8")
    css = (DASHBOARD / "monitor.css").read_text(encoding="utf-8") + _TAG_CSS
    logo = "data:image/png;base64," + base64.b64encode((DASHBOARD / "assets" / "ci1.png").read_bytes()).decode()
    scripts = [(DASHBOARD / "snapshot.js").read_text(encoding="utf-8")]
    if name == "monitor":
        html = html.replace('<script defer src="/vendor/d3.min.js"></script>', "")
        scripts.append((DASHBOARD / "vendor" / "d3.min.js").read_text(encoding="utf-8"))
    script_tag = f'<script defer src="/{name}.js"></script>'
    replacements = {'<link rel="stylesheet" href="/monitor.css">': f"<style>{css}</style>",
                    script_tag: "", 'src="/assets/ci1.png"': f'src="{logo}"'}
    for old, new in replacements.items():
        if old not in html:
            raise ValueError(f"{name}.html 구조가 바뀌었습니다: {old}")
        html = html.replace(old, new)
    scripts.append((DASHBOARD / f"{name}.js").read_text(encoding="utf-8"))
    # Run after the page is parsed, as the deferred scripts do on the server.
    return html.replace("</body>", "".join(_script(s) for s in scripts) + "\n</body>")


def _js(value):
    """A JavaScript literal that is safe inside a <script> element."""
    return json.dumps(value, ensure_ascii=False, separators=(",", ":")).replace("<", "\\u003c")


_LOADER = """<!doctype html>
<html lang="ko"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>시민 여론 관제 · 미리보기</title></head><body>
<script>window.OPINION_SNAPSHOT_DATA = %s;</script>
<script>window.OPINION_PAGES = %s;</script>
<script>(function () {
  var view = new URLSearchParams(location.search).get('view') === 'posts' ? 'posts' : 'monitor';
  document.open(); document.write(window.OPINION_PAGES[view]); document.close();
})();</script>
</body></html>
"""


def build(out, db=None):
    data = snapshot_data(db)
    out.mkdir(parents=True, exist_ok=True)
    pages = {name: page(name) for name in VIEWS}
    (out / OUTPUT).write_text(_LOADER % (_js(data), _js(pages)), encoding="utf-8")
    stale = out / "원문글목록.html"      # the post list used to be a second file
    if stale.exists():
        stale.unlink()
    return data


def main(argv=None):
    parser = argparse.ArgumentParser(description="서버 없이 여는 대시보드 미리보기 HTML 생성")
    parser.add_argument("--db", type=Path, help="수집 DB 경로 (기본 data/opinion.sqlite3)")
    parser.add_argument("--out", type=Path, default=ROOT / "미리보기", help="출력 폴더")
    parser.add_argument("--data-json", type=Path, help="(검증용) 미리보기 자료만 JSON으로 저장")
    args = parser.parse_args(argv)
    if args.data_json:
        args.data_json.write_text(json.dumps(snapshot_data(args.db), ensure_ascii=False), encoding="utf-8")
        return 0
    data = build(args.out, args.db)
    size = (args.out / OUTPUT).stat().st_size / 1e6
    print(f"{data['built_label']} 기준 · 글 {len(data['rows']):,}건 → {args.out} ({size:.1f}MB)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
