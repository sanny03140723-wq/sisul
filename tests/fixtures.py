"""Facilities with fixed search terms, so collector tests do not depend on query tuning."""
from dataclasses import replace

from opinion.facilities import resolve_facilities


def pinned(name, *queries):
    """The configured facility with the given queries on every channel."""
    return replace(resolve_facilities(name)[0], queries=tuple(queries), query_channels=())


CHEONGGYECHEON = ("청계천", "청계천")
GOCHEOK = ("고척돔", "고척스카이돔", "고척돔")
