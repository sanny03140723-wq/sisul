"""Measure how often each judgment rule is right, per channel, and write the confidence table.

The rule is the evidence a judgment rests on (flooding, council criticism, a defect, a clause's tone
...). Precision is measured on the labelled development splits only; the test splits stay for
reporting. Run after the rules or the gold sets change:

    python -m evaluation.calibrate            # print the table
    python -m evaluation.calibrate --write    # also write config/confidence.json
"""
from __future__ import annotations

import argparse
from collections import Counter
import csv
import json
from pathlib import Path

from opinion.classify import classify
from opinion.confidence import HIGH, MEDIUM, MIN_SAMPLES, rule_of
from opinion.facilities import list_facilities
from opinion.local import LocalModel
from opinion.source import Post

ROOT = Path(__file__).resolve().parents[1]
DEV = ["labels_live_dev", "labels_live_v2_dev", "labels_live_blog_dev", "labels_live_cafe_dev", "labels_live_news_dev"]
# Reviewer corrections exported by `python -m evaluation.export_reviews` count as development data.
if (ROOT / "evaluation" / "labels_reviewed.csv").is_file():
    DEV.insert(0, "labels_reviewed")   # first, so a reviewer label wins over older gold for the same post
TEST = ["labels_live_test", "labels_live_v2_test", "labels_live_blog_test", "labels_live_cafe_test", "labels_live_news_test"]
OPINIONS = ("positive", "negative", "mixed")


def judged(files):
    """(channel, rule, predicted status, gold status) for every opinion the rules predict."""
    facilities = {f.id: f for f in list_facilities()}
    model, out, seen = LocalModel(), [], set()
    for name in files:
        for r in csv.DictReader(open(ROOT / "evaluation" / f"{name}.csv", encoding="utf-8")):
            key = (r["facility_id"], r["url"])
            if key in seen:       # the same post can appear in more than one gold set
                continue
            if r["facility_id"] not in facilities:
                continue
            seen.add(key)
            d = classify(facilities[r["facility_id"]], Post(r["channel"], r["url"], r["url"], r["title"], r["snippet"],
                                                              None, "unknown", ""), model)
            status = "irrelevant" if d.relevance == "irrelevant" else d.sentiment or "held"
            if status in OPINIONS:
                out.append((r["channel"], rule_of(d.reason), status, r["gold_status"]))
    return out


def table(rows):
    """Precision per (channel, rule, status); cells with too few samples fall back to (channel, rule)
    and then to the channel's opinions as a whole."""
    exact, by_rule, by_channel = Counter(), Counter(), Counter()
    hits = Counter()
    for ch, rule, st, gold in rows:
        ok = st == gold
        for key, bucket in (((ch, rule, st), exact), ((ch, rule, "*"), by_rule), ((ch, "*", "*"), by_channel)):
            bucket[key] += 1
            hits[key] += ok
    cells = {}
    for ch, rule, st in sorted({(ch, rule, st) for ch, rule, st, _ in rows}):
        for key in ((ch, rule, st), (ch, rule, "*"), (ch, "*", "*")):
            n = exact.get(key) or by_rule.get(key) or by_channel.get(key)
            if n and n >= MIN_SAMPLES:
                break
        cells[f"{ch}|{rule}|{st}"] = {"precision": round(hits[key] / n, 3), "n": n, "from": "|".join(key)}
    return cells


def tier(precision):
    return "high" if precision >= HIGH else "medium" if precision >= MEDIUM else "low"


def main(argv=None):
    parser = argparse.ArgumentParser(description="판정 규칙별 정밀도 측정과 신뢰도 표 작성")
    parser.add_argument("--write", action="store_true", help="config/confidence.json 갱신")
    args = parser.parse_args(argv)
    cells = table(judged(DEV))
    for key, c in cells.items():
        print(f"{key:40s} 정밀도 {c['precision']:.0%}  n={c['n']:3d}  {tier(c['precision']):6s}  ({c['from']})")
    if args.write:
        out = {"measured_on": DEV, "thresholds": {"high": HIGH, "medium": MEDIUM}, "min_samples": MIN_SAMPLES,
               "cells": {k: {**v, "tier": tier(v["precision"])} for k, v in cells.items()}}
        (ROOT / "config" / "confidence.json").write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8")
        print("config/confidence.json 저장")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
