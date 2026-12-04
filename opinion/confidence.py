"""Confidence of a stored judgment, from the measured precision of the rule it rests on.

config/confidence.json is written by `python -m evaluation.calibrate --write` from the labelled
development sets. A judgment is "high" when its rule was right at least HIGH of the time on that
channel, "medium" from MEDIUM, otherwise "low". Only opinions (positive, negative, mixed) get a tier.
"""
from __future__ import annotations

from functools import lru_cache
import json
from pathlib import Path

HIGH, MEDIUM = 0.6, 0.4
MIN_SAMPLES = 8
_PATH = Path(__file__).resolve().parents[1] / "config" / "confidence.json"
# Decision reasons, as the screening rules write them, mapped to a rule name.
_RULES = [("침수", "flood"), ("의회", "critic"), ("운영의 문제", "critical"), ("이용자가 겪은", "complaint"),
          ("결함", "defect"), ("관련 구절에서", "clause")]
LABELS = {"high": "높음", "medium": "보통", "low": "낮음"}


def rule_of(reason):
    return next((name for key, name in _RULES if key in (reason or "")), "other")


@lru_cache(maxsize=1)
def _cells():
    try:
        return json.loads(_PATH.read_text(encoding="utf-8"))["cells"]
    except (OSError, ValueError, KeyError):
        return {}


def tier(channel, status, reason):
    """'high' | 'medium' | 'low' for an opinion; None for other statuses or an unmeasured rule."""
    if status not in ("positive", "negative", "mixed"):
        return None
    cells, rule = _cells(), rule_of(reason)
    cell = cells.get(f"{channel}|{rule}|{status}")
    return cell["tier"] if cell else None


def trusted_sql(statuses=("negative", "mixed")):
    """SQL condition (and its arguments) keeping posts whose opinion, if in `statuses`, comes from a
    rule rated high or medium on its channel. Other statuses always pass."""
    keys = dict((name, key) for key, name in _RULES)
    parts, args = [], []
    for cell_key, cell in _cells().items():
        channel, rule, status = cell_key.split("|")
        if status in statuses and cell["tier"] in ("high", "medium") and rule in keys:
            parts.append("(r.channel=? AND r.status=? AND json_extract(r.decision, '$.reason') LIKE ?)")
            args += [channel, status, f"%{keys[rule]}%"]
    marks = ",".join("?" * len(statuses))
    condition = f"(r.status NOT IN ({marks})" + "".join(" OR " + p for p in parts) + ")"
    return condition, [*statuses, *args]

