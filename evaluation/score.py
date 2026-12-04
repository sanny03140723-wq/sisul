"""시설별 규칙 감성 분석기를 사람 검수 결과와 비교합니다."""

from __future__ import annotations

import argparse
import csv
import json
import sys
from collections import Counter, defaultdict
from dataclasses import dataclass
from pathlib import Path
from time import perf_counter


SENTIMENTS = ("positive", "negative", "neutral", "mixed")
GOLD = {*SENTIMENTS, "irrelevant", "held"}
CHANNELS = {"cafe", "blog", "news"}
FIELDS = ("dataset", "facility_id", "channel", "url", "title", "snippet", "gold_status")


@dataclass(frozen=True)
class LabelledPost:
    dataset: str
    facility_id: str
    channel: str
    url: str
    title: str
    snippet: str
    gold_status: str


@dataclass(frozen=True)
class Observation:
    gold: str
    predicted: str
    seconds: float


def load_labels(path):
    rows = []
    seen = set()
    with path.open("r", newline="", encoding="utf-8-sig") as stream:
        reader = csv.DictReader(stream)
        missing = set(FIELDS) - set(reader.fieldnames or ())
        if missing:
            raise ValueError("검수 CSV에 열이 없습니다: " + ", ".join(sorted(missing)))
        for line, raw in enumerate(reader, 2):
            row = LabelledPost(**{key: raw.get(key) or "" for key in FIELDS})
            if row.dataset not in {"synthetic", "live"} or row.channel not in CHANNELS:
                raise ValueError(f"{line}행의 dataset 또는 channel 값을 확인하세요.")
            if not row.facility_id or not row.url or not (row.title.strip() or row.snippet.strip()):
                raise ValueError(f"{line}행에 시설 ID, URL 또는 분석할 텍스트가 비어 있습니다.")
            if row.gold_status not in GOLD:
                raise ValueError(f"{line}행의 gold_status에 사람 판정을 입력하세요: " + ", ".join(sorted(GOLD)))
            key = row.facility_id, row.url
            if key in seen:
                raise ValueError(f"{line}행의 시설 ID와 문서 URL이 중복됩니다.")
            seen.add(key)
            rows.append(row)
    if not rows:
        raise ValueError("검수할 행이 없습니다.")
    if len({row.dataset for row in rows}) > 1:
        raise ValueError("합성 예문과 실제 게시물은 별도 CSV로 평가하세요.")
    return rows


def rate(numerator, denominator):
    return {"count": numerator, "of": denominator, "percent":
            round(100 * numerator / denominator, 2) if denominator else None}


def describe(rows):
    completed = [r for r in rows if r.predicted in SENTIMENTS]
    negative = [r for r in rows if r.gold == "negative"]
    directional = [r for r in rows if r.gold in SENTIMENTS]
    confusion = {}
    for label in (*SENTIMENTS, "irrelevant", "held"):
        confusion[label] = dict(Counter(r.predicted for r in rows if r.gold == label))
    return {
        "sample_size": len(rows),
        "irrelevant_in_retained": rate(sum(r.gold == "irrelevant" for r in completed), len(completed)),
        "negatives_discarded": rate(sum(r.predicted == "irrelevant" for r in negative), len(negative)),
        "negatives_missed": rate(sum(r.predicted != "negative" for r in negative), len(negative)),
        "sentiment_agreement": rate(sum(r.predicted == r.gold for r in directional), len(directional)),
        "held": rate(sum(r.predicted == "held" for r in rows), len(rows)),
        "failure": rate(sum(r.predicted == "failed" for r in rows), len(rows)),
        "seconds_per_100": round(sum(r.seconds for r in rows) * 100 / len(rows), 3) if rows else None,
        "gold_by_prediction": confusion,
    }


def evaluate(rows, predict, model_id):
    scored = []
    for row in rows:
        start = perf_counter()
        predicted = predict(row)
        scored.append((row, Observation(row.gold_status, predicted, perf_counter() - start)))
    return _model_report(scored, model_id)


def _model_report(scored, model_id):
    observations = []
    by_facility = defaultdict(list)
    by_channel = defaultdict(list)
    for row, observation in scored:
        observations.append(observation)
        by_facility[row.facility_id].append(observation)
        by_channel[row.channel].append(observation)
    return {
        "model_id": model_id,
        "overall": describe(observations),
        "by_facility": {k: describe(v) for k, v in by_facility.items()},
        "by_channel": {k: describe(v) for k, v in by_channel.items()},
    }


def _post(row):
    from opinion.source import Post
    return Post(channel=row.channel, source_id=row.url, url=row.url, title=row.title,
                snippet=row.snippet, source_date=None, date_kind="unknown", observed_at="")


def _decision_status(decision):
    if decision.error:
        return "failed"
    if decision.relevance == "irrelevant":
        return "irrelevant"
    return decision.sentiment or "held"


def _evaluate_local(rows, facilities):
    from opinion.classify import classify
    from opinion.local import LocalModel

    model = LocalModel()

    def predict(row):
        decision = classify(facilities[row.facility_id], _post(row), model)
        return _decision_status(decision)

    return evaluate(rows, predict, model.model_id)


def run(rows, models=("local",)):
    from opinion.facilities import list_facilities
    facilities = {facility.id: facility for facility in list_facilities()}
    unknown = {r.facility_id for r in rows} - facilities.keys()
    if unknown:
        raise ValueError("등록되지 않은 시설 ID: " + ", ".join(sorted(unknown)))

    result = {"dataset": rows[0].dataset, "models": {}}
    for name in models:
        if name == "local":
            report = _evaluate_local(rows, facilities)
        else:
            raise ValueError(f"지원하지 않는 분석 모델: {name}")
        result["models"][name] = report
    return result


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("labels", type=Path)
    args = parser.parse_args(argv)
    try:
        report = run(load_labels(args.labels))
    except (ValueError, OSError, KeyError, RuntimeError) as exc:
        parser.exit(2, f"평가 오류: {exc}\n")
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
