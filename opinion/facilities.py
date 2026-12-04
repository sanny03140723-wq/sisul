"""서울시설공단 시설·사업 목록과 명칭 검색."""
from dataclasses import dataclass
from functools import lru_cache
import json
from pathlib import Path
import unicodedata


@dataclass(frozen=True)
class Facility:
    id: str
    name: str
    aliases: tuple[str, ...]
    queries: tuple[str, ...]
    scope: str
    # Channels per query; a query absent here is used on every channel.
    query_channels: tuple[tuple[str, tuple[str, ...]], ...] = ()
    # Extra names that identify the facility in text (tunnels, service names), independent of queries.
    match_names: tuple[str, ...] = ()

    def channels_for(self, query: str) -> tuple[str, ...] | None:
        return dict(self.query_channels).get(query)


_CONFIG = Path(__file__).resolve().parents[1] / "config" / "facilities.json"


@lru_cache(maxsize=1)
def _catalog() -> tuple[Facility, ...]:
    records = json.loads(_CONFIG.read_text(encoding="utf-8"))
    catalog = []
    for v in records:
        # A query is either a string or {"q": "...", "channels": ["news", ...]}.
        queries = tuple(q if isinstance(q, str) else q["q"] for q in v["queries"])
        limited = tuple((q["q"], tuple(q["channels"])) for q in v["queries"] if isinstance(q, dict))
        catalog.append(Facility(v["id"], v["name"], tuple(v["aliases"]), queries, v["scope"], limited,
                                tuple(v.get("match_names", ()))))
    return tuple(catalog)


def list_facilities() -> list[Facility]:
    return list(_catalog())


def _key(value: str) -> str:
    return "".join(unicodedata.normalize("NFKC", value).casefold().split())


def resolve_facilities(text: str) -> list[Facility]:
    query = _key(text)
    if not query:
        return []
    exact, partial = [], []
    for facility in _catalog():
        names = [_key(name) for name in (facility.name, *facility.aliases)]
        if query in names:
            exact.append(facility)
        elif any(query in name for name in names):
            partial.append(facility)
    return exact or partial
