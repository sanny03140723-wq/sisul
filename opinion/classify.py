"""Facility-specific classifications and checks against the actual text submitted."""

from __future__ import annotations

import time
from dataclasses import dataclass
from typing import TYPE_CHECKING, Protocol

if TYPE_CHECKING:
    from .facilities import Facility
    from .source import Post


EXCLUSIONS = ("location_only", "other_target", "unrelated_recruitment", "unrelated_promotion", "not_mentioned", "other")
POLARITIES = ("positive", "negative", "context")
RELEVANCE = ("related", "irrelevant", "uncertain")
SENTIMENT = ("positive", "negative", "neutral", "mixed")


@dataclass
class Decision:
    relevance: str
    sentiment: str | None
    aspect: str | None
    evidence: list[str]
    reason: str
    exclusion_reason: str | None
    error: str | None = None
    model_id: str = ""
    # Existing archives use this column for the classifier revision.
    prompt_version: str = ""
    latency_s: float = 0.0


class Classifier(Protocol):
    model_id: str
    prompt_version: str

    def predict(self, facility: Facility, post: Post) -> dict: ...


def _validate(data: object, post: Post) -> Decision:
    fields = {"relevance", "sentiment", "aspect", "evidence", "reason", "exclusion_reason"}
    if not isinstance(data, dict) or set(data) != fields:
        raise ValueError("지정한 필드만 포함한 JSON 객체가 필요합니다.")
    relevance, sentiment, excluded = data["relevance"], data["sentiment"], data["exclusion_reason"]
    if relevance not in RELEVANCE or sentiment not in (*SENTIMENT, None):
        raise ValueError("관련성 또는 감성 값이 잘못됐습니다.")
    if excluded not in (*EXCLUSIONS, None) or (excluded is not None) != (relevance == "irrelevant"):
        raise ValueError("무관 판정에만 제외 사유가 필요합니다.")
    if relevance != "related" and sentiment is not None:
        raise ValueError("무관·관련성 보류 글은 감성을 null로 반환해야 합니다.")
    reason, aspect = data["reason"], data["aspect"]
    if not isinstance(reason, str) or not reason.strip():
        raise ValueError("짧은 판정 이유가 필요합니다.")
    if aspect is not None and (not isinstance(aspect, str) or not aspect.strip()):
        raise ValueError("평가 항목은 문자열 또는 null이어야 합니다.")
    evidence = data["evidence"]
    if not isinstance(evidence, list):
        raise ValueError("근거 목록이 필요합니다.")
    quotes = []
    directions = set()
    for item in evidence:
        if not isinstance(item, dict) or set(item) != {"quote", "polarity"}:
            raise ValueError("근거는 quote와 polarity를 가져야 합니다.")
        quote, polarity = item["quote"], item["polarity"]
        if not isinstance(quote, str) or not quote.strip() or (quote not in post.title and quote not in post.snippet):
            raise ValueError("각 근거를 제목 또는 요약에서 문자 그대로 인용하세요.")
        if polarity not in POLARITIES or quote in quotes:
            raise ValueError("각 근거의 방향을 표시하고 같은 구절을 반복하지 마세요.")
        quotes.append(quote)
        directions.add(polarity)
    required = {"positive": {"positive"}, "negative": {"negative"}, "mixed": {"positive", "negative"}}
    if directions - {"context"} != required.get(sentiment, set()):
        raise ValueError("감성의 방향과 인용 근거의 방향을 일치시키세요.")
    if (sentiment == "neutral" or relevance == "irrelevant") and not quotes:
        raise ValueError("중립 또는 무관 판정에는 사실 또는 제외 맥락을 보여주는 인용이 필요합니다.")
    return Decision(relevance, sentiment, aspect, quotes, reason.strip(), excluded)


def classify(facility: Facility, post: Post, model: Classifier) -> Decision:
    started = time.monotonic()
    try:
        result = _validate(model.predict(facility, post), post)
    except ValueError as exc:
        result = Decision("uncertain", None, None, [], "분석 결과를 검증하지 못했습니다.", None, str(exc))
    result.model_id = model.model_id
    version = getattr(model, "prompt_version", None)
    if isinstance(version, str):
        result.prompt_version = version
    result.latency_s = time.monotonic() - started
    return result
